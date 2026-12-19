"""Scope removal to complete nonempty source queries, including their other axes."""
from collections import defaultdict

import pandas as pd
pd.set_option("compute.use_numexpr",False)


def bounds(s,p):
    key=s.get("filter_date")
    if not key:
        return None
    if "start_week" in p:
        return p["start_week"],p["end_week"]
    if "start_date" in p and "end_date" in p:
        return p["start_date"],p["end_date"]
    for k in (key,"period","m","q","month"):
        if k in p:
            return p[k],p[k]
    return None


def scope(s,p):
    """Return None if any effective predicate has no trustworthy stored value."""
    where={}
    for k,v in p.items():
        if k in ("start_date","end_date","start_week","end_week","limit","offset","period","m","q","month",s.get("filter_date")):
            continue
        col="_p_"+k if k in s["extra"] else k
        if col not in s["fields"] and k not in s["extra"]:
            return None
        where[col]=v
    if s["api"]=="fund_portfolio":
        where["end_date"]=p["period"]
    return where


def valid_unit(s,frame,p):
    span=bounds(s,p)
    where=scope(s,p)
    if not span or where is None or not len(frame):
        return False
    col=s["filter_date"]
    return (frame[col].between(*span).fillna(False).all() and
            all(frame[k].eq(v).fillna(False).all() for k,v in where.items()))


class Coverage:
    def __init__(self,s,units):
        self.spec=s
        self.windows=defaultdict(set)
        for p in units:
            dims=scope(s,p)
            span=bounds(s,p)
            if dims is None or not span:
                continue
            self.windows[(*span,tuple(sorted(dims)))].add(tuple(dims[k] for k in sorted(dims)))

    def includes(self,label):
        col=self.spec.get("filter_date")
        return any(col!=self.spec["date"] or lo[:len(label)]<=label<=hi[:len(label)]
                   for lo,hi,_ in self.windows)

    def mask(self,frame):
        out=pd.Series(False,index=frame.index)
        for (lo,hi,cols),vals in self.windows.items():
            good=frame[self.spec["filter_date"]].between(lo,hi).fillna(False)
            if len(cols)==1:
                good &= frame[cols[0]].isin([v[0] for v in vals])
            elif cols:
                good &= pd.MultiIndex.from_frame(frame[list(cols)]).isin(vals)
            out |= good
        return out


def removal_mask(s,old,new,covered):
    if s["mode"]=="snapshot":
        return pd.Series(bool(len(new)) and not s.get("retain_unseen"),index=old.index)
    col=s.get("filter_date")
    if col and isinstance(covered,Coverage):
        return covered.mask(old)
    # Compatibility for callers that already verified a single-column span.
    if col and covered is not None and not new.empty and col==s["date"] and not s["axis"]:
        return old[col].isin(covered)
    return pd.Series(False,index=old.index)


def price_changes(root,s,tag,state):
    """Compare the overlapping daily requests only, before adding whole histories."""
    from .files import sha
    from .client import Failure
    folder=root/"_parts/tushare"/s["api"]/tag
    bars=["open","high","low","close"]
    adjusted=[c+"_qfq" for c in bars]
    cols=s["key"]+bars+adjusted
    pieces=[]
    for k,u in state["units"].items():
        if u["state"]!="ready" or "trade_date" not in u["params"]:
            continue
        f=folder/(k+".parquet")
        if sha(f)!=u["sha"]:
            raise Failure("复权分片摘要不符")
        pieces.append(pd.read_parquet(f,columns=cols))
    changed=set()
    if pieces:
        new=pd.concat(pieces,ignore_index=True).set_index(s["key"],verify_integrity=True)
        dates=new.index.get_level_values("trade_date")
        for f in (root/"raw/tushare"/s["api"]).glob("*.parquet"):
            if f.stem.split("_")[-1][:4] not in set(dates.str[:4]):
                continue
            old=pd.read_parquet(f,columns=cols,filters=[("trade_date","in",dates.unique().tolist())])
            old=old.set_index(s["key"],verify_integrity=True)
            before,after=old.align(new,join="inner",axis=0)
            same=(before[bars].eq(after[bars]) | (before[bars].isna() & after[bars].isna())).all(axis=1)
            valid=(before[adjusted].notna() & after[adjusted].notna())
            diff=(valid & before[adjusted].ne(after[adjusted])).any(axis=1)
            hit=same & before[bars].notna().any(axis=1) & diff
            changed.update(before.index.get_level_values("ts_code")[hit])
    return sorted(changed)
