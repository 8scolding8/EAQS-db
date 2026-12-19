import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

import pandas as pd
pd.set_option("compute.use_numexpr", False)

from eaqs_db.__main__ import main
from eaqs_db.catalog import SPECS
from eaqs_db.checks import inspect_table
from eaqs_db.client import Failure
from eaqs_db.files import load, parquet, save, sha
from eaqs_db.runner import import_existing, run_api
from eaqs_db.store import normalize, partition


class ContractTests(unittest.TestCase):
    def test_all_types_known(self):
        self.assertEqual(len(SPECS), 190)
        self.assertFalse([a for a,s in SPECS.items() if s["string_fallback"]])
        for api,col,typ in (("hm_list","orgs","str"),("fund_factor_pro","trade_date_doris","str"),
                            ("report_rc","create_time","str"),("opt_vol_org","rank_no","int"),
                            ("csrc_fund_new","has_license","str")):
            self.assertEqual(SPECS[api]["types"][col], typ)

    def test_vip_width_and_types(self):
        expected = {"income":(94,86), "balancesheet":(158,150), "cashflow":(97,89),
                    "fina_indicator":(167,163), "fina_mainbz":(9,3), "forecast":(13,5), "express":(33,26)}
        for name,(width,floats) in expected.items():
            with self.subTest(name=name):
                s=SPECS[name+"_vip"]
                self.assertEqual(len(s["fields"]),width)
                self.assertEqual(s["fields"],list(s["types"]))
                self.assertEqual(list(s["types"].values()).count("float"),floats)
                self.assertEqual(s["types"]["update_flag"],"str")
                empty=normalize(s,pd.DataFrame(index=[0]),{},"t")
                for col,t in s["types"].items():
                    self.assertEqual(str(empty[col].dtype),{"float":"float64","int":"Int64","str":"string"}[t])


class SnapshotTests(unittest.TestCase):
    def setUp(self):
        tmp=tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root=Path(tmp.name).resolve()
        env=patch.dict(os.environ,EAQS_DB_DIR=str(self.root))
        env.start()
        self.addCleanup(env.stop)
        self.s=SPECS["fund_basic"]
        self.folder=self.root/"raw/tushare/fund_basic"
        self.target=self.folder/"fund_basic.parquet"
        self.cp=self.root/"_log/backfill/fund_basic.json"
        self.data=pd.DataFrame({"ts_code":["Z","A","Y"],"market":["O"]*3,
                                "found_date":["19990101",None,"20240601"]})

    def seed(self):
        frame=normalize(self.s,self.data,{},"old")
        for n,year in enumerate(["1999","0000","2024"]):
            parquet(self.folder/f"fund_basic_{year}.parquet",frame.iloc[[n]])
        save(self.cp,dict(api="fund_basic",state="done",stats=dict(rows=3,files=3),
                          units={"abc":{"state":"merged"}},published=sorted(p.name for p in self.folder.glob("*"))))
        return frame

    def test_snapshot_layout_and_full_replacement(self):
        snaps=[s for s in SPECS.values() if s["mode"]=="snapshot"]
        self.assertEqual(len(snaps),24)
        for s in snaps:
            frame=normalize(s,pd.DataFrame(index=[0]),{},"t")
            self.assertEqual(list(partition(s,frame)),[""],s["api"])
        run_api(self.root,self.s,[{}],lambda *_:(self.data,False))
        self.assertEqual(pd.read_parquet(self.target).ts_code.tolist(),["A","Y","Z"])
        new=self.data.iloc[[0,1]].copy()
        new.loc[0,"found_date"]="20261201"
        run_api(self.root,self.s,[{}],lambda *_:(new,False),tag="updates/test")
        out=pd.read_parquet(self.target)
        self.assertEqual(out.ts_code.tolist(),["A","Z"])
        self.assertTrue(pd.isna(out.found_date.iloc[0]))
        self.assertEqual(list(self.folder.glob("*.parquet")),[self.target])
        self.assertEqual(inspect_table(self.root,self.s,None,[])["level"],"OK")

    def test_multi_update_keeps_multiplicity(self):
        s=SPECS["us_basic"]
        old=pd.DataFrame({"ts_code":["B","A","A"],"list_date":["20190101",None,None]})
        run_api(self.root,s,[{}],lambda *_:(old,False))
        new=old.iloc[[2,1]].copy()
        run_api(self.root,s,[{}],lambda *_:(new,False),tag="updates/test")
        frame=pd.read_parquet(self.root/"raw/tushare/us_basic/us_basic.parquet")
        self.assertEqual(frame.ts_code.tolist(),["A","A"])
        self.assertTrue(frame.list_date.isna().all())

    def test_import_seed_sorted_by_key(self):
        src=self.root/"seed"
        parquet(src/"fund_basic/a.parquet",normalize(self.s,self.data,{},"t"))
        info=import_existing(self.root,self.s,src)
        self.assertEqual((info["partitions"],info["rows"]),(1,3))
        self.assertEqual(pd.read_parquet(self.target).ts_code.tolist(),["A","Y","Z"])

    def test_migrate_offline_rerun(self):
        expected=self.seed().sort_values(self.s["key"]).reset_index(drop=True)
        with patch("eaqs_db.__main__.read_token",side_effect=AssertionError):
            self.assertEqual(main(["migrate-snapshots"]),0)
        pd.testing.assert_frame_equal(pd.read_parquet(self.target),expected,check_exact=True)
        self.assertEqual(load(self.cp)["published"],["fund_basic.parquet"])
        self.assertEqual(load(self.cp)["stats"],{"rows":3,"files":1})
        self.assertEqual(load(self.cp)["units"],{"abc":{"state":"merged"}})
        man=pd.read_parquet(self.root/"_manifest/manifest.parquet")
        self.assertEqual(man.sha256.tolist(),[sha(self.target)])
        self.assertTrue(man.first_date.isna().all() and man.last_date.isna().all())
        status=load(self.root/"_status/status.json")
        row=next(x for x in status["tables"] if x["api"]=="fund_basic")
        self.assertEqual((row["files"],row["rows"],row["check"]),(1,3,"OK"))
        def fingerprint():
            return {p:sha(p) for p in self.root.rglob("*") if p.is_file()}
        previous=fingerprint()
        self.assertEqual(main(["migrate-snapshots"]),0)
        self.assertEqual(fingerprint(),previous)

    def test_mixed_layout_rejected_without_journal(self):
        frame=self.seed()
        parquet(self.target,frame)
        old={p:sha(p) for p in self.folder.glob("*")}
        with self.assertRaises(Failure):
            main(["migrate-snapshots"])
        self.assertEqual(old,{p:sha(p) for p in self.folder.glob("*")})

    def test_legacy_requires_migration_before_request(self):
        self.seed()
        with self.assertRaises(Failure):
            run_api(self.root,self.s,[{}],lambda *_:self.fail("不应开始下载"),tag="updates/test")
        self.assertEqual(len(list(self.folder.glob("*"))),3)

    def test_recover_after_partial_archive(self):
        self.seed()
        rename=Path.rename
        moved=[]
        def interrupt(path,dst):
            if moved:
                raise OSError("simulated interruption")
            moved.append(path.name)
            return rename(path,dst)
        with patch.object(Path,"rename",interrupt), self.assertRaises(OSError):
            main(["migrate-snapshots"])
        self.assertEqual(len(moved),1)
        self.assertTrue(self.target.is_file())
        before=sha(self.target)
        with self.assertRaises(Failure):
            run_api(self.root,self.s,[{}],lambda *_:self.fail("请求越过未完成的迁移"))
        self.assertEqual(main(["migrate-snapshots"]),0)
        self.assertEqual(sha(self.target),before)
        self.assertEqual(list(self.folder.glob("*.parquet")),[self.target])
        self.assertEqual(len(list((self.root/"_log/snapshot-migration/fund_basic").glob("*.parquet"))),3)

    def test_missing_legacy_partition_without_published_list(self):
        self.seed()
        cp=load(self.cp)
        cp.pop("published")
        save(self.cp,cp)
        (self.folder/"fund_basic_1999.parquet").rename(self.root/"hold.parquet")
        with self.assertRaises(Failure):
            main(["migrate-snapshots"])
        self.assertFalse(self.target.exists())
        self.assertEqual(len(list(self.folder.glob("*.parquet"))),2)

    def test_empty_response_does_not_erase_snapshot(self):
        run_api(self.root,self.s,[{}],lambda *_:(self.data,False))
        previous=sha(self.target)
        with self.assertRaises(Failure):
            run_api(self.root,self.s,[{}],lambda *_:(pd.DataFrame(),False),tag="updates/empty")
        self.assertEqual(sha(self.target),previous)

    def test_duplicates_across_snapshot_units(self):
        s=SPECS["fund_company"]
        row=pd.DataFrame({"name":["A"],"setup_date":["19990101"]})
        result=run_api(self.root,s,[{"page":1},{"page":2}],lambda *_:(row,False))
        self.assertEqual(result["stats"]["rows"],2)
        self.assertTrue(result["multi"])
        self.assertEqual(pd.read_parquet(self.root/"raw/tushare/fund_company/fund_company.parquet").name.tolist(),["A","A"])

    def test_changed_source_after_interruption_is_not_archived(self):
        self.seed()
        with patch.object(Path,"rename",side_effect=OSError("stop")), self.assertRaises(OSError):
            main(["migrate-snapshots"])
        src=self.folder/"fund_basic_1999.parquet"
        parquet(src,normalize(self.s,self.data,{},"different"))
        digest=sha(src)
        with self.assertRaises(Failure):
            main(["migrate-snapshots"])
        self.assertEqual(sha(src),digest)

    def test_update_can_introduce_duplicate_keys(self):
        s=SPECS["fund_company"]
        row=pd.DataFrame({"name":["A"],"setup_date":["19990101"]})
        run_api(self.root,s,[{}],lambda *_:(row,False))
        two=pd.concat([row,row],ignore_index=True)
        run_api(self.root,s,[{}],lambda *_:(two,False),tag="updates/1")
        self.assertEqual(inspect_table(self.root,s,None,[])["level"],"WARN")
        run_api(self.root,s,[{}],lambda *_:(row,False),tag="updates/2")
        self.assertEqual(len(pd.read_parquet(self.root/"raw/tushare/fund_company/fund_company.parquet")),1)

    def test_completed_snapshot_must_not_disappear(self):
        self.seed()
        self.folder.rename(self.root/"isolated")
        with self.assertRaises(Failure):
            main(["migrate-snapshots"])

    def test_checkpoint_mismatch_preserves_originals(self):
        self.seed()
        cp=load(self.cp)
        cp["stats"]["rows"]=4
        save(self.cp,cp)
        before={f.name:sha(f) for f in self.folder.iterdir()}
        with self.assertRaises(Failure):
            main(["migrate-snapshots"])
        self.assertEqual(before,{f.name:sha(f) for f in self.folder.iterdir()})
