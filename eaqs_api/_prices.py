"""Prices are calculated from stored raw prices and date-matched factors only."""
import pandas as pd
pd.set_option("compute.use_numexpr", False)

from ._core import QueryError, public, root
from ._query import Query, date_arg, limit_arg

_KEYS = ["ts_code", "trade_date"]
_FACTORS = [*_KEYS, "adj_factor"]
_PRICES = ("open", "high", "low", "close", "pre_close")
_SOURCES = {"stock": ("daily", "adj_factor"), "fund": ("fund_daily", "fund_adj")}


def _valid_factors(frame):
    if frame.duplicated(_KEYS).any():
        raise QueryError("同一代码同一天有多条因子，无法确定复权价")
    return frame[frame.adj_factor.gt(0) & frame.adj_factor.lt(float("inf"))]


def _anchors(base, table, requested, asof):
    # A symbol may have no observation in the latest partition. Search only unresolved ones.
    query = Query(base, table, end=asof, fields=_FACTORS)
    remaining = set(requested)
    selected = []
    for path in reversed(query.paths):
        dataset, condition = query.scan([path], sorted(remaining))
        batch = dataset.to_table(columns=_FACTORS, filter=condition).to_pandas()
        eligible = _valid_factors(batch.dropna(subset=["trade_date"]))
        latest = eligible.sort_values("trade_date").drop_duplicates("ts_code", keep="last")
        if not latest.empty:
            selected.append(latest)
            remaining.difference_update(latest.ts_code)
        if not remaining:
            break
    result = pd.concat(selected, ignore_index=True) if selected else pd.DataFrame(columns=_FACTORS)
    return result.rename(columns={"trade_date": "anchor_date", "adj_factor": "anchor_factor"})


@public
def get_prices(codes, start=None, end=None, adjust="none", asset="stock", asof=None,
               fields=None, limit=None, *, as_dataframe=False):
    """Return raw or adjusted OHLC and previous close. Leave turnover and volume unchanged."""
    if adjust not in ("none", "hfq", "qfq") or asset not in _SOURCES:
        raise QueryError("adjust 仅支持 none、hfq、qfq，asset 仅支持 stock、fund")
    limit, asof = limit_arg(limit), date_arg(asof)
    base = root()
    daily, factor = _SOURCES[asset]
    query = Query(base, daily, codes, start, end, fields)
    prices, count = query.read(limit, extra=_KEYS)
    columns = [*query.fields, "adj_factor", "adjust", "anchor_date", "anchor_factor"]
    meta = dict(tables=[daily, factor], asset=asset, adjust=adjust, asof=asof)
    if prices.empty:
        missing = None if count else 0
        meta.update(missing_factor_rows=missing, missing_anchor_rows=missing,
                    missing_adjustment_rows=missing)
        return query.response(pd.DataFrame(columns=columns), count, limit, as_dataframe, **meta)

    requested = prices.ts_code.dropna().unique().tolist()
    factors, _ = Query(base, factor, requested, start, end, _FACTORS).read()
    result = prices.merge(_valid_factors(factors), how="left", on=_KEYS, validate="many_to_one")
    result["adjust"] = adjust
    if adjust == "qfq":
        anchors = _anchors(base, factor, requested, asof)
        result = result.merge(anchors, how="left", on="ts_code", validate="many_to_one")
    else:
        result["anchor_date"] = result["anchor_factor"] = None
    no_factor = result.adj_factor.isna()
    no_anchor = result.anchor_factor.isna() & (adjust == "qfq")
    meta.update(missing_factor_rows=int(no_factor.sum()), missing_anchor_rows=int(no_anchor.sum()),
                missing_adjustment_rows=int((no_factor | no_anchor).sum()) if adjust != "none" else 0)
    if adjust != "none":
        for column in _PRICES:
            if column in result:
                result[column] = result[column] * result.adj_factor
                if adjust == "qfq":
                    result[column] = result[column] / result.anchor_factor
    return query.response(result[columns], count, limit, as_dataframe, **meta)
