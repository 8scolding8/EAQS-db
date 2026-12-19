import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import pandas as pd
pd.set_option("compute.use_numexpr",False)
from eaqs_db.__main__ import main
from eaqs_db.catalog import SPECS
from eaqs_db.checks import check,inspect_table
from eaqs_db.files import load,save,Lock,sha
from eaqs_db.overview import manifest,status
from eaqs_db.store import normalize,publish


class DB3(unittest.TestCase):
    def setUp(self):
        tmp=tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root=Path(tmp.name)
        env=patch.dict(os.environ,EAQS_DB_DIR=str(self.root))
        env.start()
        self.addCleanup(env.stop)
        self.days=pd.bdate_range("20261102","20261217").strftime("%Y%m%d").tolist()

    def put(self,api,rows):
        s=SPECS[api]
        publish(self.root,s,normalize(s,pd.DataFrame(rows),{},"2026-12-17T14:30:00+00:00"))

    def prices(self):
        self.put("daily",[dict(ts_code=str(i),trade_date=d,open=1,close=1+i,vol=2,amount=4)
                           for d in self.days for i in range(10)])

    def mutate(self,api,change):
        f=next((self.root/"raw/tushare"/api).glob("*.parquet"))
        change(pd.read_parquet(f)).to_parquet(f,index=False)

    def finding(self,api,rule,end="20261217"):
        out=inspect_table(self.root,SPECS[api],end,self.days)
        return [i for i in out["issues"] if i["rule"]==rule and i["level"]!="OK"]

    def test_catalog_schema_nulls_and_rerun(self):
        self.prices()
        manifest(self.root)
        self.assertEqual(main(["catalog"]),0)
        folder=self.root/"catalog"
        a=pd.read_parquet(folder/"tables.parquet")
        fields=pd.read_parquet(folder/"fields.parquet")
        self.assertEqual(set(SPECS),set(a.api))
        self.assertEqual(len(a),190)
        daily=fields[fields.api=="daily"].set_index("field")
        self.assertEqual(daily.index.tolist(),SPECS["daily"]["fields"]+["_src","_fetched_utc"])
        self.assertEqual(daily.loc["amount","unit"],"千元")
        self.assertEqual(daily.loc["high","all_null"],"是")
        self.assertEqual(daily.loc["close","all_null"],"否")
        self.assertEqual(fields.loc[fields.api=="shibor","all_null"].unique().tolist(),["未判"])
        self.assertEqual(main(["catalog"]),0)
        pd.testing.assert_frame_equal(a,pd.read_parquet(folder/"tables.parquet"))
        self.mutate("daily",lambda df:df.iloc[10:])
        manifest(self.root)
        main(["catalog"])
        entry=pd.read_parquet(folder/"tables.parquet").set_index("api").loc["daily"]
        self.assertEqual(entry.rows,(len(self.days)-1)*10)
        self.assertEqual(entry.first_date,self.days[1])

    def test_catalog_drives_status(self):
        main(["catalog"])
        f=self.root/"catalog/tables.parquet"
        x=pd.read_parquet(f)
        x.loc[x.api=="daily",["name","group"]]=["行情测试","目录测试"]
        x.to_parquet(f,index=False)
        row=next(r for r in status(self.root)["tables"] if r["api"]=="daily")
        self.assertEqual((row["name"],row["group"]),("行情测试","目录测试"))

    def test_requested_empty(self):
        save(self.root/"_log/backfill/libor.json",dict(state="done",units={"u":dict(
             state="empty",params={"start_date":"20261207","end_date":"20261211"})}))
        main(["catalog"])
        t=pd.read_parquet(self.root/"catalog/tables.parquet").set_index("api")
        self.assertEqual(t.loc["libor","availability"],"请求过、窗口内无数据")
        self.assertEqual(t.loc["cyq_chips","availability"],"未下载")
        self.assertNotIn(check(self.root)["libor"]["level"],["WARN","FAIL"])

    def test_price_and_non_price(self):
        self.put("index_daily",[dict(ts_code="X",trade_date=self.days[-1],open=-2,vol=-4,pct_chg=-8)])
        bad=self.finding("index_daily","取值范围")
        self.assertEqual({i["field"] for i in bad},{"open","vol"})

    def test_bad_key_and_schema(self):
        self.prices()
        self.mutate("daily",lambda df:pd.concat([df,df.iloc[:1]],ignore_index=True))
        self.assertTrue(self.finding("daily","主键不重复"))
        self.mutate("daily",lambda df:df.drop(columns=["high"]))
        self.assertTrue(self.finding("daily","列与登记一致"))

    def test_missing_day_and_short_history(self):
        self.put("fund_adj",[dict(ts_code="X",trade_date=d) for d in self.days[-8:] if d!=self.days[-4]])
        self.assertIn(self.days[-4],str(self.finding("fund_adj","交易日齐全")))
        self.assertFalse(self.finding("fund_adj","行数骤降"))

    def test_fall_uses_previous_twenty(self):
        self.prices()
        self.mutate("daily",lambda x:x[(x.trade_date!=self.days[-2])|(x.ts_code=="0")])
        self.assertIn(self.days[-2],str(self.finding("daily","行数骤降")))

    def test_latest(self):
        self.prices()
        self.mutate("daily",lambda x:x.iloc[:-30])
        self.assertTrue(self.finding("daily","最新日期不落后"))

    def test_period(self):
        self.put("cn_gdp",[dict(quarter=x) for x in ["2026Q1","2026Q3"]])
        self.assertIn("2026Q2",str(self.finding("cn_gdp","期数连续")))

    def test_week_in_progress(self):
        for a in ("stk_weekly_monthly","stk_week_month_adj","fut_weekly_monthly"):
            self.put(a,[dict(ts_code="X",freq="week",trade_date="20261211",end_date="20261217")])
            self.assertFalse(self.finding(a,"最新日期不落后"))
            self.assertFalse(self.finding(a,"交易日齐全"))

    def test_delay(self):
        self.put("margin_detail",[dict(ts_code="X",trade_date=d) for d in self.days[:-1]])
        self.assertFalse(self.finding("margin_detail","最新日期不落后"))
        self.assertFalse(self.finding("margin_detail","交易日齐全"))

    def test_check_during_write(self):
        self.prices()
        manifest(self.root)
        save(self.root/"_log/checks.json",{"preserve":True})
        with tempfile.TemporaryDirectory() as ext, patch.dict(os.environ,EAQS_DB_TMP=ext):
            with Lock(self.root):
                main(["check"])
            results=list(Path(ext).glob("*/checks-concurrent.json"))
            self.assertEqual(len(results),1)
            self.assertIn("daily",load(results[0])["tables"])
        self.assertEqual(load(self.root/"_log/checks.json"),{"preserve":True})
        self.assertFalse((self.root/"_log/checks-concurrent.json").exists())

    def test_signed_net_flow_is_not_an_ownership_ratio(self):
        self.put("moneyflow_dc",[dict(ts_code="X",trade_date="20261217",buy_lg_amount_rate=-10)])
        self.assertFalse(self.finding("moneyflow_dc","取值范围"))
        self.mutate("moneyflow_dc",lambda x:x.assign(buy_lg_amount_rate=-101.))
        self.assertTrue(self.finding("moneyflow_dc","取值范围"))

    def test_snapshot_loss_with_known_baseline(self):
        self.put("stock_basic",[dict(ts_code=str(n)) for n in range(8)])
        save(self.root/"_log/backfill/stock_basic.json",dict(state="done",stats={"rows":10},units={}))
        self.assertTrue(self.finding("stock_basic","行数骤降"))

    def test_published_closes_only(self):
        from eaqs_db.periods import expected_date
        meta={"lag":1,"hhmm":905}
        x=SPECS["margin"]
        self.assertEqual(expected_date(x,self.days[-1],self.days,meta,"2026-12-17T00:00:00+00:00"),"20261215")
        self.assertEqual(expected_date(x,self.days[-1],self.days,meta,"2026-12-17T01:30:00+00:00"),"20261216")

    def test_daily_missing_not_disguised_as_no_download(self):
        save(self.root/"_log/backfill/daily.json",dict(state="done",stats={"rows":3},units={}))
        self.assertEqual(check(self.root)["daily"]["level"],"FAIL")

    def test_foreign_session_not_an_sse_session(self):
        self.put("us_tradecal",[dict(cal_date=d,is_open=int(d!="20261215")) for d in self.days[-4:]])
        self.put("us_tycr",[dict(date=d) for d in ["20261214","20261216","20261217"]])
        self.assertFalse(self.finding("us_tycr","交易日齐全"))

    def test_monthly_gap(self):
        self.put("cn_cpi",[dict(month=d) for d in ["202609","202611"]])
        self.assertIn("202610",str(self.finding("cn_cpi","期数连续")))

    def test_ci_exception_only_for_documented_zero_pattern(self):
        self.put("ci_daily",[dict(ts_code="X.CI",trade_date="20261217",open=0,high=0,low=0,vol=0)])
        self.assertEqual([x["level"] for x in self.finding("ci_daily","取值范围")],["WARN"])
        self.mutate("ci_daily",lambda x:x.assign(open=-1.))
        self.assertIn("FAIL",[x["level"] for x in self.finding("ci_daily","取值范围")])

    def test_market_missing_when_other_market_has_rows(self):
        self.put("fut_trade_cal",[dict(exchange=code,cal_date=d,is_open=1)
                                  for code in ("DCE","CZCE") for d in self.days[-3:]])
        self.put("fut_daily",[dict(ts_code=code,trade_date=d) for code in ("A.DCE","B.ZCE")
                              for d in self.days[-3:] if not (code=="A.DCE" and d==self.days[-2])])
        self.assertIn("DCE",str(self.finding("fut_daily","交易日齐全")))

    def test_configured_rules_everywhere(self):
        from eaqs_db.dictionary import RULES
        self.assertEqual(set(RULES["tables"]),set(SPECS))
        for ex in RULES["exceptions"]:
            self.assertTrue(ex["evidence"] and ex["reason"])
            self.assertLessEqual(set(ex["tables"]),set(SPECS))
        for name,x in RULES["tables"].items():
            self.assertIn("取值范围",x["rules"])
            if x["kind"]=="day":
                self.assertIn("交易日齐全",x["rules"])
            if x["kind"] in ("mixed","week","month","quarter"):
                self.assertIn("期数连续",x["rules"])

    def test_changed_data_during_write_fails_closed(self):
        from eaqs_db.checks import check_concurrent
        self.prices()
        manifest(self.root)
        self.mutate("daily",lambda x:x.iloc[5:])
        with self.assertRaisesRegex(RuntimeError,"清单版本变化"):
            check_concurrent(self.root)
        self.assertFalse((self.root/"_log/checks-concurrent.json").exists())
