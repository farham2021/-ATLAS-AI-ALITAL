import datetime as dt
import hashlib
import importlib.util
import json
from pathlib import Path
import tempfile
import unittest
from urllib.error import HTTPError
from research.atlas_history_archive import archive, UTC

def module(name):
    spec=importlib.util.spec_from_file_location(name,Path(__file__).parent/"research"/(name+".py"))
    mod=importlib.util.module_from_spec(spec);spec.loader.exec_module(mod);return mod

daily=module("atlas-historical-backfill")
closed=module("atlas-ohlcv-auto-backfill")

class HistoryArchiveTests(unittest.TestCase):
    def setUp(self):
        self.now=dt.datetime(2026,1,1,4,30,tzinfo=UTC)
        self.end=int(self.now.timestamp()*1000)//daily.DAY*daily.DAY
    def points(self):
        return {"prices":[[self.end-i*daily.DAY,100+i] for i in range(31)]+[[self.end+500,777],[self.end+daily.DAY,888]]}
    def test_daily_boundaries(self):
        rows=daily.daily_points(self.points(),self.now,30)
        self.assertEqual(len(rows),30)
        self.assertLess(rows[-1][0],self.end)
        with self.assertRaises(ValueError):daily.daily_points({"prices":[[self.end-1,4]]},self.now,30)
    def test_rate_limit_partial(self):
        def read(url,params,headers):
            self.assertIn("api.coingecko.com",url)
            if url.endswith("/markets"):return [{"id":"bitcoin","symbol":"btc","market_cap_rank":1},{"id":"ethereum","symbol":"eth","market_cap_rank":2}]
            if "ethereum" in url:raise HTTPError(url,429,"rate",{},None)
            return self.points()
        series,errors,requested=daily.collect(self.now,30,2,read,lambda _:None)
        self.assertEqual((len(series),requested),(1,2))
        self.assertEqual(errors["ethereum"],"HTTP_429")
        with tempfile.TemporaryDirectory() as d:
            p=Path(d)/"daily.json";s=archive("DAILY",series,errors,requested,self.now,p)
            env=json.loads(p.read_bytes());self.assertEqual(hashlib.sha256(env["payload"].encode()).hexdigest(),env["sha256"])
            self.assertEqual(s["status"],"PARTIAL");self.assertEqual(s["supabase_writes"],0)
    def test_same_venue_closed_archive(self):
        def read(url,params):
            self.assertIn("okx.com",url)
            step={"4H":14400000,"1Dutc":86400000}[params["bar"]]
            end=int(self.now.timestamp()*1000)//step*step
            rows=[[str(end-i*step),"100","102","98","101","1","1","100","1"] for i in range(1,251)]
            return {"code":"0","data":rows}
        series,errors,requested=closed.collect(self.now,["BTC"],read)
        self.assertEqual((len(series),errors,requested),(2,{},2))
        self.assertEqual({x["source"] for x in series},{"OKX_SWAP"})
        self.assertTrue(all(x["coverage_complete"] for x in series))
    def test_total_failure_preserves_evidence(self):
        with tempfile.TemporaryDirectory() as d:
            p=Path(d)/"empty.json";s=archive("DAILY",[],{"catalog":"HTTP_402"},1,self.now,p)
            self.assertEqual(s["status"],"UNAVAILABLE")
            self.assertTrue(p.exists())
