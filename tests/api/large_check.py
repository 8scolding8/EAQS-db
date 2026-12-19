"""DB-7c synthetic pilot only. New samples use 12 years x 250 days x 10,000 codes."""
import csv
import hashlib
import json
import os
from pathlib import Path
import subprocess
import sys
import time
from uuid import uuid4

import pandas as pd
pd.set_option("compute.use_numexpr", False)
import numpy as np
import pyarrow as pa
import pyarrow.parquet as pq

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
sys.path.insert(0, str(HERE.parent.parent))  # 包根：eaqs_api、eaqs_db
BASE = HERE / "synthetic-30m"
N = 10_000
YEARS = range(2010, 2022)
CASES = {
    "filter": ("SELECT ts_code,trade_date,close,vol FROM tushare.daily "
               "WHERE trade_date BETWEEN '20150101' AND '20161231' "
               "AND ts_code IN ('S00001','S04129','S09234') ORDER BY ts_code,trade_date"),
    "daily": ("SELECT trade_date,count(*) AS n,sum(vol) AS volume,min(close) AS low_price,"
              "max(close) AS high_price FROM tushare.daily GROUP BY trade_date ORDER BY trade_date"),
    "join": ("SELECT s.sector,count(*) AS n,sum(d.vol) AS volume,sum(d.close) AS sum_close "
             "FROM tushare.daily d JOIN tushare.stock_basic s ON s.ts_code=d.ts_code "
             "GROUP BY s.sector ORDER BY s.sector"),
    "overflow": "SELECT ts_code,trade_date,close FROM tushare.daily; -- test exact count",
}


def digest(x):
    return hashlib.sha256(json.dumps(x, sort_keys=True, separators=(",", ":"), allow_nan=False).encode()).hexdigest()


def generate():
    BASE.mkdir()
    for folder in ("catalog", "_manifest", "raw/tushare/daily", "raw/tushare/stock_basic"):
        (BASE / folder).mkdir(parents=True)
    parts, tables, fields = [], [], []
    codes = np.array([f"S{i:05}" for i in range(N)])
    info = pa.table({"ts_code": codes, "sector": (np.arange(N) * 7 + 3) % 25})
    rel = "raw/tushare/stock_basic/stock_basic.parquet"
    pq.write_table(info, BASE / rel, compression="snappy")
    parts.append(dict(api="stock_basic", path=rel, rows=N))
    series = np.arange(N * 10, dtype=np.int64)
    code = pa.array(np.tile(codes, 10))
    for year in YEARS:
        days = pd.bdate_range(f"{year}-01-01", periods=250).strftime("%Y%m%d").to_numpy()
        rel = f"raw/tushare/daily/daily_{year}.parquet"
        path = BASE / rel
        with_writer = None
        try:
            for pos in range(0, 250, 10):
                daynum = (year - YEARS.start) * 250 + pos + series // N
                # Quarter-unit values give exact, independently reproducible sums.
                close = (100 + (series % N * 13 + daynum * 71) % 12001) * 0.25
                vol = (daynum * 103 + series % N * 7) % 500003
                batch = pa.table(dict(ts_code=code, trade_date=np.repeat(days[pos:pos+10], N),
                                      close=close, vol=vol, open=close-0.25, high=close+0.5,
                                      low=close-0.5, amount=vol*close))
                if with_writer is None:
                    with_writer = pq.ParquetWriter(path, batch.schema, compression="snappy")
                with_writer.write_table(batch, row_group_size=50000)
        finally:
            if with_writer is not None:
                with_writer.close()
        parts.append(dict(api="daily", path=rel, rows=250*N))
        print("synthetic", year, path.stat().st_size, flush=True)
    for api, names, mode, key, date in (
            ("daily", batch.column_names, "by_day", "ts_code + trade_date", "trade_date"),
            ("stock_basic", info.column_names, "snapshot", "ts_code", "无")):
        subset = [p for p in parts if p["api"] == api]
        tables.append(dict(api=api, key=key, mode=mode, date=date, files=len(subset),
                           rows=sum(p["rows"] for p in subset), availability="合成测试", updated_utc=None))
        fields.extend(dict(api=api, ordinal=i, field=f) for i, f in enumerate(names))
    for name, data in (("catalog/tables", tables), ("catalog/fields", fields), ("_manifest/manifest", parts)):
        pq.write_table(pa.Table.from_pylist(data), BASE / f"{name}.parquet")
    (BASE / "SYNTHETIC.md").write_text(
        "# 人工合成压力样本，非真实行情\n\n12 个年份，每年取前 250 个工作日，每天 10000 个虚构代码。"
        "价格和成交量均为确定性数学序列。stock_basic 是 10000 行合成分类维表。生成规则见 large_check.py。\n",
        encoding="utf8")


def oracle():
    """Read on-disk columns with PyArrow. All calculations use independent pandas batches."""
    info = pq.ParquetFile(BASE / "raw/tushare/stock_basic/stock_basic.parquet").read().to_pandas()
    assert info.ts_code.is_unique and len(info) == N
    by_day, by_sector, selected = [], [], []
    files = sorted((BASE / "raw/tushare/daily").glob("daily_*.parquet"))
    assert len(files) == len(YEARS)
    total = 0
    for f in files:
        pf = pq.ParquetFile(f)
        assert pf.metadata.num_rows == 250*N
        for b in pf.iter_batches(batch_size=100000, columns=["ts_code", "trade_date", "vol", "close"]):
            chunk = b.to_pandas()
            total += len(chunk)
            mask = chunk.trade_date.between("20150101", "20161231") & chunk.ts_code.isin(
                ["S00001", "S04129", "S09234"])
            if mask.any():
                selected.append(chunk.loc[mask, ["ts_code", "trade_date", "close", "vol"]])
            by_day.append(chunk.groupby("trade_date").agg(n=("vol","size"), volume=("vol","sum"),
                                                          low_price=("close","min"), high_price=("close","max")))
            merged = chunk.merge(info, on="ts_code", how="inner", validate="many_to_one")
            assert len(merged) == len(chunk)
            by_sector.append(merged.groupby("sector").agg(n=("vol","size"), volume=("vol","sum"),
                                                         sum_close=("close","sum")))
    assert total == 30_000_000
    frames = {
        "filter": pd.concat(selected).sort_values(["ts_code","trade_date"]),
        "daily": pd.concat(by_day).groupby(level=0).agg({"n":"sum","volume":"sum","low_price":"min",
                                                        "high_price":"max"}).reset_index(),
        "join": pd.concat(by_sector).groupby(level=0).sum().reset_index(),
    }
    assert frames["join"].n.sum() == frames["daily"].n.sum() == total
    return {**{key: (len(df), df.to_dict("records")) for key, df in frames.items()}, "overflow": (total, [])}


def run_one(case):
    import eaqs_api as api
    import psutil
    proc = psutil.Process()
    baseline = proc.memory_info().rss
    start = time.perf_counter()
    result = api.query(CASES[case], limit=5000 if case == "daily" else None)
    elapsed = time.perf_counter() - start
    peak = proc.memory_info().peak_wset
    print(json.dumps(dict(case=case, elapsed=round(elapsed, 6), rss_start=baseline, peak_wset=peak,
                          count=result["total_rows"], truncated=result["truncated"], rows=result["rows"]),
                     separators=(",", ":"), allow_nan=False))


def run_all(dest):
    dest.mkdir(exist_ok=False)
    env = {k: os.environ[k] for k in ("SYSTEMROOT", "PATH", "TEMP", "TMP", "WINDIR") if k in os.environ}
    env.update(EAQS_DB_DIR=str(BASE), EAQS_DB_API_LOG_DIR=str(dest/"logs"))
    expected = oracle()
    summary = []
    for name in CASES:
        job = subprocess.run([sys.executable, "-I", "-B", "-X", "utf8", str(HERE/"large_check.py"), name],
                             env=env, cwd=HERE, timeout=120, capture_output=True, encoding="utf8")
        if job.returncode:
            raise RuntimeError(name + " " + job.stderr[-400:])
        got = json.loads(job.stdout)
        count, rows = expected[name]
        actual = got.pop("rows")
        assert got["case"] == name and got["count"] == count and got["truncated"] == (name == "overflow")
        assert len(actual) == len(rows)
        diff = sum(a[k] != b[k] for a,b in zip(actual,rows,strict=True) for k in b)
        assert diff == 0 and digest(actual) == digest(rows), (name,diff)
        print(name, got, "diff", diff, flush=True)
        summary.append([name, "合成数据", 30000000, count, len(actual), got["elapsed"], got["rss_start"],
                        got["peak_wset"], round(got["peak_wset"]/2**20,2), 512, 2, 60, diff, "是",
                        digest(rows),digest(actual),CASES[name]])
    with (dest/"大表对账.csv").open("x", encoding="utf-8-sig", newline="") as f:
        writer = csv.writer(f)
        writer.writerow(["查询","来源","事实表行数","查询总行数","返回行数","SQL耗时秒","调用前RSS字节",
                         "独立进程峰值工作集字节","峰值MiB","DuckDB内存MB","线程","超时秒","差异格",
                         "与pandas一致","pandas结果SHA256","SQL结果SHA256","SQL"])
        writer.writerows(summary)
    return summary


if __name__ == "__main__":
    if sys.argv[1:] == ["generate"]:
        generate()
    elif len(sys.argv)==2 and sys.argv[1] in CASES:
        run_one(sys.argv[1])
    else:
        folder = HERE / ("large-" + uuid4().hex[:12])
        print(folder.name, flush=True)
        run_all(folder)
