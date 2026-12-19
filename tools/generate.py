"""Build the pinned, offline contract from DB-0 and the approved workbook."""
import argparse
import csv
import os
import tempfile
import hashlib
import json
import re
from pathlib import Path

import openpyxl

REVIEW = {
    'namechange':'全市场按起止日，超限二分到单日。DB-0 偏移次行不稳。',
    'stk_shock':'全市场日期窗，超限到单日。DB-0 仅 20261117 以后有证据。',
    'stk_high_shock':'全市场日期窗，超限到单日。DB-0 仅 20261118 以后有证据。',
    'stk_alert':'全市场起止日，未限类别。20261118 以前没有命中证据。',
    'margin_coll':'全市场逐日，单日触顶隔离。DB-0 偏移不稳。',
    'dc_member':'当日 dc_index 代码目录逐板块拆分。单日偏移 100000 仍有行。',
    'etf_sh_cons':'当日 etf_bs_sh_detail 代码目录逐基金拆分。偏移 100000 仍有行。',
    'etf_sz_cons':'按日分页，预计超过 100000 时改用 etf_bs_sz_detail 逐代码。实测 83330–84844。',
    'index_weight':'index_basic 全部不同指数代码，含无权重的空窗。DB-0 已证五个样本。',
    'ci_index_weight_d':'全类型按日，返回 index_type 入键。仅 20261216 样本有证据。',
    'fund_share':'SH、SZ 逐日及 O 季末。DB-0 的 E 为空，SH、SZ 各有 968、782 行，O 有存量。',
    'csrc_fund_new':'全公司按报告日期窗，触顶二分。DB-0 偏移不稳。',
    'fut_basic':'CFFEX、DCE、CZCE、SHFE、INE、GFEX 各取普通 1、连续 2。DB-0 实测六所普通合约及 DCE 连续合约。',
    'fut_trade_cal':'按六所分别取起止日，不跨所填补。取 DB-0 六所计划，空分区保留。',
    'fut_weekly_monthly':'逐日 week、month 分开，触顶分六所。频率来自 DB-0，偏移未证。',
    'fut_holding':'CFFEX、SHFE、DCE、CZCE、INE、GFEX 逐日分所。整日 4000 行触顶，偏移未证。',
    'fut_index_daily':'仅 DB-0 已证 NHCI.NH、NHAI.NH、NHII.NH、NHMI.NH、NHECI.NH，未证完整目录。',
    'fut_rcpt_mat':'逐日全品种，阈值以 DB-0 为准。仅近段有数，缺 fut_code 单报。',
    'fut_trade_param':'按交易日全合约，触顶隔离。偏移未证，仅近段有数。',
    'fut_trade_param_cfx':'按交易日取 CFFEX 专表。DB-0 偏移未证。',
    'fut_trade_param_gfe':'按交易日取 GFEX 专表。仅近期样本，单日 4767 行达到规划宽度时停下。',
    'fut_trade_param_dce':'按交易日取 DCE 专表。仅近段有数，偏移未证。',
    'cn_schedule':'月参数 m，全标题。DB-0 仅近月命中，历史空单位照记。',
    'fina_mainbz_vip':'逐季 P、D、I 拆分，查询类型补入键。DB-0 的 I 探针有数，尚未证实各类互斥。',
}

VIP_WIDTHS = {"income_vip":94, "balancesheet_vip":158, "cashflow_vip":97,
              "fina_indicator_vip":167, "fina_mainbz_vip":9, "forecast_vip":13, "express_vip":33}
PACKAGE = Path(__file__).resolve().parent.parent / "eaqs_db"


def overrides():
    path = PACKAGE / "field_overrides.csv"
    text = path.read_text(encoding="utf-8")
    if hashlib.sha256(text.encode()).hexdigest() != "5aa206b84fd1c92a803680485e73acfdc142797a46b82b0bc268bf83e0bfbf73":
        raise ValueError("字段补充登记版本不符")
    result = {}
    for row in csv.DictReader(text.splitlines()):
        fields = result.setdefault(row["api"], {})
        name, kind = row["field"], row["type"]
        if name in fields or not row["source"] or kind not in {"str","int","float"}:
            raise ValueError("重复、无来源或未知字段类型")
        fields[name] = kind
    return result


def refine_plans(result):
    # One code covers a continuous interval. Preserve separate history windows
    # so that oversized slices can be split before the 100000-offset barrier.
    plans={
        "etf_sh_cons":("etf_bs_sh_detail",90), "etf_sz_cons":("etf_bs_sz_detail",90),
        "dc_member":("dc_index",90), "cyq_chips":("stock_basic",365),
        "index_weight":("index_basic",3653),
    }
    for api,(directory,width) in plans.items():
        key="index_code" if api=="index_weight" else "ts_code"
        if result[api]["scope"]:
            result[api]["scope"]="以 "+directory+" 代码并集为准，逐代码取连续区间，超限先拆日期。"
        result[api].update(mode="by_code",directory=directory,window_days=width,axis={},
            params={key:"{code}","start_date":"{start}","end_date":"{end}"},
            strategy="按目录逐代码取连续区间，保留自然日，分页接近偏移上限时二分日期。")
    result["fut_trade_param_gfe"].update(offset=True,limit=3000,
        params={"trade_date":"{day}","limit":3000},scope="按日分页，核对偏移与末页。")
    result["fund_portfolio"].update(ann_window=3,limit=6000,single_day_max_offset=2000000,
        params={"period":"{period}","start_date":"{start}","end_date":"{end}","limit":6000},
        strategy="按报告期和公告日分段，跨日大窗二分，单日超十万继续分页，未见末页则拒绝合并。")


# Calendar-day disclosures and events that can be backdated by the provider.
ANNOUNCEMENTS=set("""st namechange stk_managers new_share dividend stk_shock stk_high_shock
    stk_alert pledge_detail repurchase share_float stk_holdernumber stk_holdertrade
    stk_seasoned report_rc block_trade fund_div csrc_fund_new""".split())
STAMPS={"stk_week_month_adj","stk_weekly_monthly","fut_weekly_monthly"}


def update_rules(spec,estimate,notes):
    api,mode=spec["api"],spec["mode"]
    column={"namechange":"ann_date","fut_weekly_detail":"week",
            "fund_portfolio":"ann_date"}.get(api,spec["date"])
    if mode=="snapshot":
        column,basis=None,"全表快照，属性日期不作窗口。"
    elif mode=="by_code" and "start_date" not in spec["params"]:
        column,basis=None,"仅按代码整段取，无日期窗，保留旧行。"
    elif mode=="by_day" and api!="opt_factor":
        key=next(k for k,v in spec["params"].items() if v=="{day}")
        basis=f"DB-0 逐日参数 {key}，发布前再核对返回列。"
        if api=="hsgt_top10":
            column,basis=None,"返回日期有歧义，_p_trade_date 仅为请求标签，不撤行。"
    elif mode=="by_period" and api!="fund_portfolio":
        key=next(k for k,v in spec["params"].items() if v in ("{period}","{month}","{quarter}","{week_end}"))
        basis=f"DB-0 按 {key} 取报告期或观测期，单元另限类型。"
    else:
        basis="DB-5 非空实取对照 "+api+"，按实际查询区间与附加条件核对。"
    if column and column not in spec["fields"]:
        raise ValueError(api+" 筛选列缺失")
    weekly=None
    if mode=="by_range" and estimate["calls"]<=50:
        weekly="full"
    elif api in ANNOUNCEMENTS or api=="hsgt_top10":
        weekly="full" if estimate["calls"]<=50 else "window"
    if api in ("forecast_vip","express_vip","disclosure_date","top10_holders","top10_floatholders","fund_portfolio"):
        weekly="report"
    return dict(filter_date=column,filter_basis=basis,weekly=weekly,
                timestamps=["end_date"] if api in STAMPS else [],
                timestamp_basis="DB-5 取数对照 rev_view_u16，计算截至日期" if api in STAMPS else "",
                morning=notes[api]["lag"]==1)


def generate(folder):
    def checked(rel, sha):
        f = folder / rel
        if hashlib.sha256(f.read_bytes()).hexdigest() != sha:
            raise ValueError(f.name + ' 版本不符')
        return f
    rules = checked('DB-0/接口取法.json','d73a845b5c6a035a4874fb625b765ce91cac0b285325b0d47d0470ec4c5a2e4d')
    excel = checked('tushare_数据库总表.xlsx','609ff50c6c5b08fa978805a74bda58d878aca1bf0a4a82b94b376184c7cd221a')
    wb = openpyxl.load_workbook(excel, data_only=True, read_only=True)
    source = json.loads(rules.read_text('utf-8-sig'))
    types = {(a,k):t for a,_,k,t,*rest in list(wb['输出字段明细'].values)[1:] if k}
    supplement = overrides()
    assert len(source)==190 and {a['api'] for a in source}=={r[5] for r in list(wb['入库接口'].values)[1:]}
    wb.close()
    assert set(REVIEW)=={a['api'] for a in source if a['requires_scope_review']}
    result = {}
    aux = {'_query_date':'_p_trade_date', '_type':'_p_type'}
    for a in source:
        api, est = a['api'], a['estimate']
        assert re.fullmatch('[a-z_0-9]+',api)
        k = [aux.get(s,s) for s in a['key'] if s not in ('_row_sha256','_occurrence')]
        date = aux.get(a['date_col'],a['date_col'])
        fields = a['fields']
        raw = {s:types[api,s] for s in fields}
        patch = supplement.pop(api, {})
        if api in VIP_WIDTHS:
            if len(patch)!=VIP_WIDTHS[api] or not set(raw)<=set(patch):
                raise ValueError(api+" 财务字段不完整")
            raw = patch
            fields = list(raw)
        else:
            if set(patch)!={name for name,value in raw.items() if value not in ("int","float","str")}:
                raise ValueError(api+" 类型补充范围不符")
            raw.update(patch)
        fixed = {s:t if t in ('int','float') and not (s.endswith('_date') or s in (date,'month','quarter','date')) else 'str' for s,t in raw.items()}
        unknown = [s for s,t in raw.items() if t not in ('int','float','str')]
        need = [s[3:] for s in k if s.startswith('_p_')]
        axis = a['axis']
        for s in axis:
            if s in ('type','freq','market','exchange','curr_type','fut_type') and s not in fields and s not in need:
                need.append(s)
                if s in ('freq','type','fut_type'):
                    k.append('_p_'+s)
        result[api] = dict(api=api,name=a['name'],group=a['category'],mode=a['mode'],freq=a['freq'],
            fields=fields, types=fixed, string_fallback=unknown, date=date,key=k,extra=need,
            params=a['params'],axis=axis,start=est['base'],observed=a['start'],block=est['block'],
            limit=a['page_limit'],offset=bool(a['offset_supported']),minute_doc=a['minute_doc'],
            rate=a['per_minute'],batch=a['batch'],budget_rows=est['rows'],budget_bytes=round(est['MB']*1e6),
            month=bool(est['base'] and est['MB']/max(1,(int(est['through'][:4])-int(est['base'][:4])+1))>1000),
            copy=a['existing']=='直接复制',multi=bool(a['key_duplicates']),
            scope=REVIEW.get(api,''),missing=a['missing_fields'])
    refine_plans(result)
    notes=json.loads((PACKAGE/"dictionary.json").read_text("utf-8"))
    for item in source:
        spec=result[item["api"]]
        spec.update(update_rules(spec,item["estimate"],notes))
    if supplement or any(s["string_fallback"] for s in result.values()):
        raise ValueError("存在未登记的接口或类型")
    return result

if __name__=='__main__':
    p=argparse.ArgumentParser()
    p.add_argument('folder',type=Path)
    p.add_argument('--replace',action='store_true',help='仅允许替换 DB-3 的已知旧合同')
    args=p.parse_args()
    data=generate(args.folder)
    payload=json.dumps(data, ensure_ascii=False,indent=2, allow_nan=False).encode('utf-8')
    dest=PACKAGE/'contracts.json'
    old=dest.read_bytes() if dest.exists() else None
    if old!=payload:
        if old is not None and (not args.replace or hashlib.sha256(old).hexdigest()!=
                '747a077c4738890602581844996b0111b78b34fbde06c3a1b2ed18da8d23f82f'):
            raise SystemExit('已有登记内容不同，拒绝替换')
        with tempfile.NamedTemporaryFile(dir=PACKAGE, delete=False) as h:
            tmp=Path(h.name)
            h.write(payload)
        try:
            if (dest.read_bytes() if dest.exists() else None)!=old:
                raise SystemExit('生成期间合同发生变化')
            os.replace(tmp,dest)
        finally:
            tmp.unlink(missing_ok=True)
    print(len(data),hashlib.sha256(payload).hexdigest())
    print('aux',[(x['api'],x['extra']) for x in data.values() if x['extra']])
    print('fallback',sum(len(x['string_fallback']) for x in data.values()))
    print('month',[x['api'] for x in data.values() if x['month']])
