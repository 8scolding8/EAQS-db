"""Offline catalog. Field order follows the physical contract, including lineage."""
import csv
from pathlib import Path

import pandas as pd
pd.set_option("compute.use_numexpr",False)
import pyarrow.parquet as pq
import pyarrow.compute as pc

from .catalog import SPECS
from .files import load,parquet,atomic,sha
from .store import partition_date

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


def build(root,cache=None):
    notes=field_notes()
    tables,fields=[],[]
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
        tables.append(dict(api=api,name=meta["name"],group=meta["group"],availability=state,
            source="Tushare Pro",mode=s["mode"],key=" + ".join(s["key"]),date=s["date"] or "无",
            freq=s["freq"],release=release,lag=meta["lag"],hhmm=meta["hhmm"],
            start=start,first_date=first,last_date=last,history=history,
            rows=n if files else None,fields=len(physical(s)),business_fields=len(s["fields"]),
            files=len(files),bytes=size if files else None,updated_utc=stamp,checked_utc=checked,
            primary="tushare/"+api,backup=meta["backup"],seam="无",evidence=meta["evidence"],
            note=" ".join(x for x in info if x)))
        for ordinal,(k,dtype) in enumerate(physical(s).items(),1):
            if k in s["fields"]:
                entry=notes[api,k]
            else:
                label={"_src":"原始数据来源","_fetched_utc":"该行采集时间（UTC）"}.get(k,"取数参数 "+k[3:])
                entry=dict(meaning=label,unit="—",default="不适用",source="采集程序 normalize",unit_source="技术列")
            fields.append(dict(api=api,table=meta["name"],ordinal=ordinal,field=k,type=dtype,
                meaning=entry["meaning"],unit=entry["unit"],default=entry["default"],
                all_null=("否" if k in nonempty else "是") if n else "未判",availability=state,
                source=entry["source"],unit_source=entry["unit_source"]))
    directory=root/"catalog"
    if directory.absolute()!=directory.resolve():
        raise ValueError("目录被重定向")
    frame=pd.DataFrame(tables)
    for k in ("rows","bytes","hhmm"):
        frame[k]=frame[k].astype("Int64")
    parquet(directory/"tables.parquet",frame)
    parquet(directory/"fields.parquet",pd.DataFrame(fields))
    return len(tables),len(fields)


def table_labels(root):
    path=root/"catalog/tables.parquet"
    if not path.is_file():
        return NOTES
    if path.absolute()!=path.resolve():
        raise ValueError("重定向的目录")
    frame=pd.read_parquet(path,columns=["api","name","group","release","lag","hhmm"])
    if set(frame.api)!=set(SPECS) or frame.api.duplicated().any():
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
        "接口名 中文名 分类 数据状态 来源 取法 主键 日期列 频率 出数时间（北京时间） 滞后交易日 时刻HHMM 登记起点 实际起点 最新日期 历史覆盖 行数 字段数 业务字段数 文件数 字节数 行采集时间UTC 最近检查点UTC 主源 备用源 接缝日 时间依据 说明",
        "接口名 中文表名 序号 字段名 类型 中文含义 单位 官网默认显示 库里全空 数据状态 字段依据 单位依据"]
    widths=[[26,33,34,22,17,15,44,19,12,39,13,14,16,16,16,29,16,11,14,11,16,32,32,30,66,14,39,84],
            [25,32,9,30,11,57,21,16,12,22,43,42]]
    for index,(item,title) in enumerate([("tables","表"),("fields","字段")]):
        data=pq.ParquetFile(root/"catalog"/(item+".parquet")).read()
        heads=labels[index].split()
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
