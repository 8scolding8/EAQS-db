"""Full-history calibration and loss detection. No source access."""
import tempfile
import unittest
from collections import Counter
from pathlib import Path

import pandas as pd
pd.set_option("compute.use_numexpr",False)
from eaqs_db.catalog import SPECS
from eaqs_db.checks import check,compact
from eaqs_db.dictionary import RULES,NOTES
from eaqs_db.files import load
from eaqs_db.periods import calendar_for,continuity,count_drops,expected_date
from eaqs_db.store import normalize,publish


class Historical(unittest.TestCase):
    def gaps(self,api,end,cal,dates,parts=None,windows=()):
        out=[]
        policy=RULES["tables"][api]
        sessions,groups=calendar_for(policy,cal)
        continuity(SPECS[api],policy,sessions,groups,Counter(dates),parts or {},end,
                   NOTES[api],None,{},windows,lambda *a,**kw:out.append(a))
        return [i for i in out if i[0]!="OK"]

    def test_exchange_launch_and_first_day_loss(self):
        days=["19910701","19910702","19910703","19910704"]
        parts={"SSE":dict.fromkeys(days,1),"SZSE":dict.fromkeys(days[2:],1)}
        self.assertFalse(self.gaps("trade_cal",days[-1],{},days,parts))
        del parts["SZSE"][days[2]]
        self.assertEqual([x[2] for x in self.gaps("trade_cal",days[-1],{},days,parts)],[days[2]])

    def test_verified_open_only_history_keeps_missing_open_day(self):
        ds=["20141226","20141227","20141228","20141229"]
        other={x:dict.fromkeys(ds,1) for x in ("SHFE","CZCE","DCE")}
        sessions={m:[ds[0],ds[-1]] for m in other}
        parts=dict(other,CFFEX={ds[0]:1})
        gaps=self.gaps("fut_trade_cal",ds[-1],sessions,ds,parts)
        self.assertEqual([x[2] for x in gaps],["20141229"])

    def test_same_date_status_notes_remain_intact(self):
        rows=[dict(rule="交易日齐全",period="20261217",level=l,reason=l,field="",n=None)
              for l in ("OK","WARN")]
        result=dict(issues=rows,reason="WARN",level="WARN")
        self.assertEqual(compact("fut_holding",result,{}),result)

    def test_calendar_short_nonhistorical_window(self):
        ds=["20261215","20261216"]
        self.assertFalse(self.gaps("trade_cal",ds[-1],{},ds,{m:dict.fromkeys(ds,1) for m in ("SSE","SZSE")}))

    def test_bond_closures_do_not_mask_other_days(self):
        dates=["20261009","20261012","20261013","20261110","20261111","20261112"]
        for name in ("us_tbr","us_tycr","us_trycr","us_tltr","us_trltr"):
            bad=self.gaps(name,dates[-1],{"US":dates},[dates[i] for i in (0,3,5)])
            self.assertEqual([x[2] for x in bad],["20261013"])
            self.assertEqual(expected_date(SPECS[name],"20261111",dates),"20261110")
        for a in ("us_tbr","us_tycr"):
            self.assertTrue(self.gaps(a,"20101011",{"US":["20101008","20101011"]},["20101008"]))
        self.assertTrue(self.gaps("vix_index","20261012",{"US":dates},["20261009"]))

    def test_source_boundary_is_fixed_not_current_min(self):
        dates=["20230414","20230417","20230418"]
        w=[("20200101",dates[-1],"merged")]
        bad=self.gaps("moneyflow_mkt_dc",dates[-1],{"SSE":dates},dates[-1:],windows=w)
        self.assertEqual([x[2] for x in bad],["20230417"])

    def test_early_gap_only_exempts_known_window(self):
        days=["20110930","20111003","20111130","20111201"]
        self.assertEqual([x[2] for x in self.gaps("hibor",days[-1],{"HK":days},days[:1])],["20111201"])

    def test_release_boundary_is_not_moving_with_data(self):
        self.assertEqual(expected_date(SPECS["us_pce"],"20261216",[]),"202610")
        self.assertEqual(expected_date(SPECS["us_pce"],"20270116",[]),"202611")
        self.assertEqual(expected_date(SPECS["broker_recommend"],"20261202",[]),"202611")
        self.assertEqual(expected_date(SPECS["broker_recommend"],"20261204",[]),"202612")
        self.assertEqual(expected_date(SPECS["cn_gdp"],"20261216",[]),"2026Q3")
        self.assertEqual([x[2] for x in self.gaps("us_pce","20261216",{},["20260801","20261001"])],["202609"])

    def test_first_month_lost_when_earlier_windows_exist(self):
        gaps=self.gaps("us_pmi","20220315",{},["20220101","20220201"],windows=[("20191230","20211228","merged")])
        self.assertEqual([x[2] for x in gaps],["202112"])
        self.assertFalse(self.gaps("us_pmi","20220315",{},["20220201"],windows=[("20220201","20220310","merged")]))

    def test_monthly_publication_date_and_quarter_rollover(self):
        self.assertEqual(expected_date(SPECS["cn_cpi"],"20261208",[]),"202610")
        self.assertEqual(expected_date(SPECS["cn_ppi"],"20261209",[]),"202611")
        self.assertEqual(expected_date(SPECS["fx_reserves"],"20261206",[]),"202610")
        self.assertEqual(expected_date(SPECS["fx_reserves"],"20261207",[]),"202611")
        self.assertEqual(expected_date(SPECS["cn_gdp"],"20270104",[]),"2026Q4")

    def test_history_full_week_closure_not_partial_week(self):
        ds=["20261106","20261116","20261120","20261127"]
        gaps=self.gaps("stk_account","20261127",{"SSE":ds},["20261106","20261127"])
        self.assertEqual([g[2] for g in gaps],["202647"])

    def test_core_boundaries_and_missing_predecessor(self):
        ds=pd.bdate_range("20261102",periods=21).strftime("%Y%m%d").tolist()
        for n,expected in [(79,["FAIL"]),(80,["WARN"]),(85,["WARN"]),(90,[])]:
            c=dict.fromkeys(ds,100);c[ds[-1]]=n
            out=[]
            count_drops(c,ds,lambda *a,**kw:out.append(a[0]),{"core":True})
            self.assertEqual(out,expected)
            del c[ds[3]]
            out.clear()
            count_drops(c,ds,lambda *a,**kw:out.append(a[0]),{"core":True})
            self.assertNotIn("FAIL",out)

    def test_market_failure_even_if_every_one_of_its_rows_is_missing(self):
        days=["20261214","20261215","20261216"]
        groups={"HK":days,"US":days}
        issues=self.gaps("index_global",days[-1],groups,days,{"US":dict.fromkeys(days,1)})
        self.assertTrue(any(i[2]==days[1] and "HK" in i[3] for i in issues))
        self.assertNotIn("行数骤降",RULES["tables"]["index_global"]["rules"])

    def test_detail_ledger_and_max_severity(self):
        with tempfile.TemporaryDirectory() as folder:
            root=Path(folder);ds=["19910701","19910702","19910703","19910704","19910705"]
            spec=SPECS["trade_cal"]
            rows=[dict(cal_date=d,is_open=1,exchange=m) for m,days in
                  [("SSE",ds),("SZSE",[ds[-1]])] for d in days]
            publish(root,spec,normalize(spec,pd.DataFrame(rows),{},"2026-12-17T13:00:00Z"))
            a=check(root,ds[-1])["trade_cal"]
            self.assertEqual(a["level"],"FAIL")
            self.assertEqual(len(a["issues"]),1)
            self.assertEqual(a["issues"][0]["n"],2)
            self.assertEqual([i["period"] for i in load(root/"_log/check-details.json")["trade_cal"]["交易日齐全"]],ds[2:4])
            self.assertEqual(a,check(root,ds[-1],write=False)["trade_cal"])
