"""Offline catalog. Field order follows the physical contract, including lineage.

S2 起：表目录在原 28 列后加 12 列（来源角色、可见范围、来源编号、对应 tushare 接口、数据说明、出处、
为什么不用 tushare、实测依据、谁定的、下次复核、原文件及 SHA-256、换源中顶上的备用源），字段目录加「原字段名」；
入库了的非 tushare 数据集（替代源、用户上传）排在 190 张 tushare 表后面。tushare 各行的原 28 列不变。"""
import csv
import json
from pathlib import Path

import pandas as pd
pd.set_option("compute.use_numexpr",False)
import pyarrow.parquet as pq
import pyarrow.compute as pc

from .catalog import SPECS
from .files import load,parquet,atomic,sha
from .layout import folder,src_tag
from .store import partition_date

SOURCE_COLUMNS=["role","visibility","source_id","tushare_api","description","origin","why_not_tushare",
                "source_evidence","decided_by","review_on","original_files","failover_to"]

HERE=Path(__file__).parent
NOTES=load(HERE/"dictionary.json")
RULES=load(HERE/"quality.json")
if set(NOTES)!=set(SPECS) or set(RULES["tables"])!=set(SPECS):
    raise ValueError("目录或校验配置与接口清单不一致")


def physical(s):
    return {**s["types"],**{"_p_"+k:"str" for k in s["extra"]},"_src":"str","_fetched_utc":"str"}


def receipts(root,api):
    log=root/"_log"
    files=[log/"backfill"/(api+".json"),*sorted((log/"updates").glob("*/"+api+".json"))]
    return [load(f) for f in files if f.is_file()]


def availability(has_data,cps):
    if has_data:
        return "有数据"
    units=[u["state"] for c in cps for u in c.get("units",{}).values()]
    if units and all(s=="empty" for s in units):
        return "请求过、窗口内无数据"
    if units:
        return "已请求、未落盘"
    return "未下载"


def window_note(api,cps):
    if not any(c.get("units") for c in cps):
        return "无已执行的取数单位，仅登记。"
    policy=RULES["tables"][api]
    if "E16" in policy["exceptions"]:
        return "窗口内收到空响应。DB-0 仅用较早样本，是否停更待核（E16）。"
    if policy["kind"]=="month":
        return "月度表，检查点显示本次请求为空。所选窗口不能证明月度数据缺失或接口停更。"
    return "仅确认本次窗口为空，未据此判定停更。见该表取数检查点。"


def field_notes():
    with (HERE/"fields.csv").open(encoding="utf-8-sig",newline="") as h:
        rows=list(csv.DictReader(h))
    notes={(r["api"],r["field"]):r for r in rows}
    if len(notes)!=len(rows) or set(notes)!={(a,k) for a,s in SPECS.items() for k in s["fields"]}:
        raise ValueError("字段字典与合同不一致")
    return notes


def scan(root,s,cache=None):
    files=sorted((root/"raw/tushare"/s["api"]).glob("*.parquet"))
    rows=size=0
    first=last=stamp=None
    populated=set()
    col=partition_date(s)
    for f in files:
        path=f.relative_to(root).as_posix()
        fact=cache.get(path,"catalog") if cache else None
        if fact is None:
            if f.resolve()!=f.absolute():
                raise ValueError("重定向的数据文件")
            pf=pq.ParquetFile(f)
            if pf.schema_arrow.names!=list(physical(s)):
                raise ValueError(f.name+" 列与登记不一致，请先执行 check")
            count=pf.metadata.num_rows
            available=set()
            lower=upper=fetched=None
            for i,key in enumerate(pf.schema_arrow.names):
                if key in available and key not in (col,"_fetched_utc"):
                    continue
                # Missing Parquet statistics are not evidence for an empty column.
                stats=[pf.metadata.row_group(r).column(i).statistics for r in range(pf.num_row_groups)]
                if key in (col,"_fetched_utc") or any(not st or not st.has_null_count for st in stats):
                    values=pf.read(columns=[key])[key]
                    if values.null_count==len(values):
                        continue
                    available.add(key)
                    lo,hi=pc.min_max(values).as_py().values()
                    if key==col:
                        lower=lo
                        upper=hi
                    if key=="_fetched_utc":
                        fetched=hi
                elif any(st.num_values for st in stats):
                    available.add(key)
            fact=[count,f.stat().st_size,lower,upper,fetched,sorted(available)]
            if cache:
                cache.put(path,"catalog",fact)
        n,b,lo,hi,st,cols=fact
        rows+=n
        size+=b
        if lo:
            first=min(first or lo,lo)
            last=max(last or hi,hi)
        if st:
            stamp=max(stamp or st,st)
        populated.update(cols)
    return files,rows,size,first,last,stamp,populated


def scan_files(root,files,names,col,cache=None):
    """非 tushare 数据集的分区摘要：(行数, 字节, 首日, 末日, 最晚采集时间, 有值的列)。列名或列序与登记不符就报错。"""
    rows=size=0
    first=last=stamp=None
    populated=set()
    for f in files:
        path=f.relative_to(root).as_posix()
        fact=None
        if cache:
            try:
                fact=cache.get(path,"catalog")
            except KeyError:
                fact=None
        if fact is None:
            if f.resolve()!=f.absolute():
                raise ValueError("重定向的数据文件")
            pf=pq.ParquetFile(f)
            if pf.schema_arrow.names!=names:
                raise ValueError(f.name+" 列与登记不一致，请先执行 check")
            table=pf.read()
            available=sorted(k for k in names if table[k].null_count<len(table))
            lo=hi=fetched=None
            if col and len(table):
                lo,hi=pc.min_max(table[col]).as_py().values()
            if len(table):
                fetched=pc.max(table["_fetched_utc"]).as_py()
            fact=[table.num_rows,f.stat().st_size,lo,hi,fetched,available]
            if cache:
                try:
                    cache.put(path,"catalog",fact)
                except KeyError:
                    pass
        n,b,lo,hi,st,cols=fact
        rows+=n
        size+=b
        if lo:
            first=min(first or lo,lo)
            last=max(last or hi,hi)
        if st:
            stamp=max(stamp or st,st)
        populated.update(cols)
    return rows,size,first,last,stamp,populated


def _from(source):
    if source=="#sheet":
        return "（xlsx 页名）"
    if source.startswith("#") and source[1:].isdigit():
        return f"（第 {int(source[1:])+1} 列）"
    return source


def other_entries(root,cache=None):
    """入库了的非 tushare 数据集（替代源、用户上传）的目录行和字段行。没入库的不进目录（S2，我定）。"""
    from sources import SUBSTITUTE,load as registry
    reg=registry(root=root)
    tables,fields=[],[]
    for ident in reg.active():
        item=reg.get(ident)
        receipt=load(root/"_log/ingest"/(ident+".json"))
        files=sorted(folder(root,ident).glob("*.parquet"))
        if receipt is None and not files:
            continue
        names=[f["name"] for f in item["fields"]]+["_src","_fetched_utc"]
        n,size,first,last,stamp,nonempty=scan_files(root,files,names,item["date"],cache)
        state="有数据" if n else "未入库"
        role=item["role"]
        if role==SUBSTITUTE:
            info=[f"替代源：{item['why_not_tushare']}。", item.get("note")]
        else:
            info=[f"用户上传：{item['origin']}。", item.get("tushare_note"), item.get("note")]
        history=(first+" 至 "+last) if first and last else ("无日期列" if n and not item["date"] else state)
        tables.append(dict(api=ident,name=item["name"],group=item["group"],availability=state,
            source=reg.source_name(item["source"]),mode="file" if item["date"] else "snapshot",
            key=" + ".join(item["key"]),date=item["date"] or "无",freq=item["freq"],
            release="不适用（文件入库，不自动更新）",lag=None,hhmm=None,start=first,first_date=first,
            last_date=last,history=history,rows=n if files else None,fields=len(names),
            business_fields=len(item["fields"]),files=len(files),bytes=size if files else None,
            updated_utc=stamp,checked_utc=(receipt or {}).get("utc"),primary=src_tag(ident),backup="无",
            seam="无",evidence=("本机登记表 registry.local.toml" if ident in reg.local
                               else "来源登记表 sources/registry.toml"),
            note=" ".join(x for x in info if x),
            role=role,visibility=item["visibility"],source_id=item["source"],tushare_api=item["tushare_api"],
            description=item.get("description",""),origin=item["origin"],
            why_not_tushare=item.get("why_not_tushare",""),source_evidence=item.get("evidence",""),
            decided_by=item.get("decided_by",""),review_on=item.get("review_on") or "",
            original_files=json.dumps((receipt or {}).get("files",[]),ensure_ascii=False,separators=(",",":")),
            failover_to=""))
        technical={"_src":"原始数据来源（来源/名称）",
                   "_fetched_utc":("原文件记的采集时间" if item["fetched"]!="ingest"
                                   else "这份原文件第一次入库的时间（UTC）")}
        specs=[*item["fields"],*({"name":k,"type":"str","meaning":v,"unit":"—"} for k,v in technical.items())]
        for ordinal,f in enumerate(specs,1):
            tech=f["name"] in technical
            fields.append(dict(api=ident,table=item["name"],ordinal=ordinal,field=f["name"],type=f["type"],
                meaning=f["meaning"],unit=f["unit"],default="不适用",
                all_null=("否" if f["name"] in nonempty else "是") if n else "未判",availability=state,
                source="采集程序 ingest" if tech else "来源登记表",unit_source="技术列" if tech else "来源登记表",
                source_field="" if tech else _from(f["from"])))
    return tables,fields


def build(root,cache=None):
    notes=field_notes()
    tables,fields=[],[]
    failover=load(root/"_log/failover.json",{})
    for api,s in SPECS.items():
        meta=NOTES[api]
        files,n,size,first,last,stamp,nonempty=scan(root,s,cache)
        cps=receipts(root,api)
        state=availability(n>0,cps)
        dates=[c.get("finished_utc") or c.get("updated_utc") for c in cps if c.get("state")=="done"]
        checked=max(filter(None,dates),default=None)
        info=[meta["note"],s.get("scope"),meta["description"]]
        policy=RULES["tables"][api]
        exceptions=policy["exceptions"]
        start=policy.get("source_start",s["start"])
        release=meta["release"]
        if "source_start" in policy:
            info.append(f"原取数起点 {s['start']}，按回填空窗口及非空首期登记校验起点 {start}（E23）。")
        if policy["kind"]=="calendar":
            info.append("各市场起点 "+"、".join(k+" "+RULES["venue_starts"][k] for k in policy["markets"]))
        if "period_lag" in policy and release=="未注明":
            unit="个季度" if policy["kind"]=="quarter" else "个月"
            release=f"估算，滞后 {policy['period_lag']} {unit}"
            if policy.get("release_by_month"):
                release+="，已登记月份按发布日程核查"
            elif policy.get("release_day"):
                release+=f"，从月内第 {policy['release_day']} 日起查"
        if "E24" in exceptions:
            info.append("美股日历另扣债市假日，历史有值的例外继续查（E24）。")
        if policy.get("session_reference"):
            info.append("港美分市场检查，其他市场仅查已核实的历史日期是否丢失（E10）。")
        if "zero_quote" in policy:
            info.append("郑商所主力收盘为零且量额均明确为零按无成交占位处理（E27）。")
        if policy.get("last_verified"):
            info.append(f"首批末日 {policy['last_verified']}，连续尾空，未查到正式停更依据（E28）。")
        if "E17" in exceptions or "E19" in exceptions:
            info.append("这张表里的零价表示没有成交，不是成交价（仅限校验标为 OK 的无成交占位行）。其他零价按日核查。")
        if "E20" in exceptions or "E21" in exceptions:
            info.append("符合例外清单的首日下限或期权昨收零值为占位，不是成交价。")
        if not n and state!="已请求、未落盘":
            info.insert(0,window_note(api,cps))
        if s["mode"]=="snapshot":
            info.insert(0,"整表快照，无观测期，上市等属性日期不作历史边界。")
        if first and last:
            history=first+" 至 "+last
        else:
            history=state if not n else "快照，无观测期" if s["mode"]=="snapshot" else "日期缺失"
        # 换源期间（eaqs failover open 批准过）接缝日写进 seam，顶上的备用源写进 failover_to；平时 seam 仍是「无」
        switch=failover.get(api)
        tables.append(dict(api=api,name=meta["name"],group=meta["group"],availability=state,
            source="Tushare Pro",mode=s["mode"],key=" + ".join(s["key"]),date=s["date"] or "无",
            freq=s["freq"],release=release,lag=meta["lag"],hhmm=meta["hhmm"],
            start=start,first_date=first,last_date=last,history=history,
            rows=n if files else None,fields=len(physical(s)),business_fields=len(s["fields"]),
            files=len(files),bytes=size if files else None,updated_utc=stamp,checked_utc=checked,
            primary="tushare/"+api,backup=meta["backup"],seam=switch["from"] if switch else "无",
            evidence=meta["evidence"],note=" ".join(x for x in info if x),
            role="主源",visibility="public",source_id="tushare",tushare_api=api,
            description=meta.get("description") or "",origin="Tushare Pro 接口 "+api,why_not_tushare="",
            source_evidence="",decided_by="",review_on="",original_files="",
            failover_to=switch["standby"] if switch else ""))
        for ordinal,(k,dtype) in enumerate(physical(s).items(),1):
            if k in s["fields"]:
                entry=notes[api,k]
            else:
                label={"_src":"原始数据来源","_fetched_utc":"该行采集时间（UTC）"}.get(k,"取数参数 "+k[3:])
                entry=dict(meaning=label,unit="—",default="不适用",source="采集程序 normalize",unit_source="技术列")
            fields.append(dict(api=api,table=meta["name"],ordinal=ordinal,field=k,type=dtype,
                meaning=entry["meaning"],unit=entry["unit"],default=entry["default"],
                all_null=("否" if k in nonempty else "是") if n else "未判",availability=state,
                source=entry["source"],unit_source=entry["unit_source"],
                source_field=k if k in s["fields"] else ""))
    more_tables,more_fields=other_entries(root,cache)
    tables.extend(more_tables)
    fields.extend(more_fields)
    directory=root/"catalog"
    if directory.absolute()!=directory.resolve():
        raise ValueError("目录被重定向")
    frame=pd.DataFrame(tables)
    # 非 tushare 行没有滞后交易日（lag 为空）；用可空整数，tushare 各行的值和类型（int64）不变
    for k in ("rows","bytes","hhmm","lag"):
        frame[k]=frame[k].astype("Int64")
    parquet(directory/"tables.parquet",frame)
    parquet(directory/"fields.parquet",pd.DataFrame(fields))
    return len(tables),len(fields)


def table_labels(root):
    """数据集编号 → 中文名、分类、出数时间等。S2 起目录里还有入库了的非 tushare 数据集，tushare 的 190 张必须齐。"""
    path=root/"catalog/tables.parquet"
    if not path.is_file():
        return NOTES
    if path.absolute()!=path.resolve():
        raise ValueError("重定向的目录")
    frame=pd.read_parquet(path,columns=["api","name","group","release","lag","hhmm"])
    if not set(SPECS)<=set(frame.api) or frame.api.duplicated().any():
        raise ValueError("表目录缺项或重复")
    return frame.set_index("api").to_dict("index")


def export_book(root,path):
    """Read both completed Parquets. Do not infer units or recalculate metrics here."""
    from openpyxl import Workbook
    from openpyxl.styles import Alignment,Font,PatternFill
    from openpyxl.utils import get_column_letter
    book=Workbook()
    book.remove(book.active)
    labels=[
        "接口名 中文名 分类 数据状态 来源 取法 主键 日期列 频率 出数时间（北京时间） 滞后交易日 时刻HHMM 登记起点 实际起点 最新日期 历史覆盖 行数 字段数 业务字段数 文件数 字节数 行采集时间UTC 最近检查点UTC 主源 备用源 接缝日 时间依据 说明"
        " 来源角色 可见范围 来源编号 对应tushare接口 数据说明 出处 不用tushare的原因 实测依据 谁定的 下次复核 原文件及SHA-256 换源中顶上的备用源",
        "接口名 中文表名 序号 字段名 类型 中文含义 单位 官网默认显示 库里全空 数据状态 字段依据 单位依据 原字段名"]
    widths=[[26,33,34,22,17,15,44,19,12,39,13,14,16,16,16,29,16,11,14,11,16,32,32,30,66,14,39,84,
             12,12,12,18,40,40,40,40,24,14,60,24],
            [25,32,9,30,11,57,21,16,12,22,43,42,24]]
    for index,(item,title) in enumerate([("tables","表"),("fields","字段")]):
        data=pq.ParquetFile(root/"catalog"/(item+".parquet")).read()
        # S2 之前建的目录没有后加的列，只导出它有的列
        heads=labels[index].split()[:data.num_columns]
        widths[index]=widths[index][:data.num_columns]
        assert len(heads)==data.num_columns==len(widths[index])
        sheet=book.create_sheet(title)
        sheet.sheet_view.showGridLines=False
        sheet.freeze_panes="C2" if index==0 else "E2"
        sheet.sheet_properties.pageSetUpPr.fitToPage=True
        sheet.sheet_properties.tabColor=["163551","147467"][index]
        sheet.auto_filter.ref="A1:"+get_column_letter(data.num_columns)+str(data.num_rows+1)
        for pos,width in enumerate(widths[index],1):
            sheet.column_dimensions[get_column_letter(pos)].width=width
        for i,values in enumerate([heads]+list(zip(*(col.to_pylist() for col in data.columns))),1):
            lines=1
            for pos,val in enumerate(values,1):
                cell=sheet.cell(i,pos,val)
                if isinstance(val,str):
                    cell.data_type="s"
                color="143550" if pos<=2 else "294457"
                bg="F1F6FA" if i%2==0 else "FFFFFF"
                if i==1:
                    color,bg="FFFFFF",("173956" if pos<=4 else "155968")
                elif val in ("请求过、窗口内无数据","未注明","未下载","是"):
                    color,bg="884600","FFF0D4"
                elif val=="有数据":
                    color,bg="116053","E0F4EF"
                cell.font=Font(name="Arial",size=10,color=color,bold=i==1 or pos==1)
                cell.fill=PatternFill("solid",fgColor=bg)
                cell.alignment=Alignment(vertical="center",wrap_text=True)
                if isinstance(val,int) and i>1:
                    cell.number_format="0000" if heads[pos-1]=="时刻HHMM" else "#,##0"
                if isinstance(val,str):
                    n=sum(1 if ord(c)<128 else 2 for c in val)
                    lines=max(lines,1+n//max(1,widths[index][pos-1]-3)+val.count("\n"))
            sheet.row_dimensions[i].height=33 if i==1 else min(392,17*lines+9)
    with atomic(path) as tmp:
        book.save(tmp)
    return sha(path)
