import unittest
import datetime as dt
from atlas_paper_trade_setups import extract, report
from atlas_core import UTC, WATCHLIST, encode, validate_snapshot
class PaperJEVTests(unittest.TestCase):
    def setUp(self):
        self.now=dt.datetime(2026,1,1,4,30,tzinfo=UTC)
        self.row=dict(symbol="BTC",instrument="BTC-USDT-SWAP",source="OKX_SWAP",paper_only=True,candle_closed_at="2026-01-01T04:00:00+00:00",price=100,side="LONG",entry=100,sl=90,tp1=115,tp2=125,rr=99,signal_id="a"*32,mtf_aligned=True)
    def rows(self,**changes):
        return extract({"market":"PERPETUAL_4H_RESEARCH","assets":[{**self.row,**changes}]},self.now)
    def test_valid(self):
        rows=self.rows()
        self.assertEqual(len(rows),len(WATCHLIST))
        self.assertEqual(rows[0]["status"],"RESEARCH_ONLY")
        self.assertEqual(rows[0]["rr"],2.5)
    def test_invalid(self):
        for change in (dict(tp2=119),dict(sl=110),dict(candle_closed_at="2026-01-01T00:00:00+00:00"),dict(candle_closed_at="2026-01-01T08:00:00+00:00"),dict(paper_only=False),dict(signal_id=""),dict(entry=float("nan"))):
            x=next(x for x in self.rows(**change) if x["symbol"]=="BTC")
            self.assertEqual(x["status"],"UNAVAILABLE")
            self.assertNotIn("entry",x)
    def test_wait(self):
        x=self.rows(side="WAIT")[0]
        self.assertEqual(x["status"],"WAIT")
        self.assertNotIn("entry",x)
    def test_duplicate(self):
        with self.assertRaises(ValueError):extract({"market":"PERPETUAL_4H_RESEARCH","assets":[self.row,self.row]},self.now)
    def test_report(self):
        text,counts=report(self.rows(),{"ts_utc":self.now.isoformat()})
        self.assertIn("OKX%3ABTCUSDT.P",text)
        self.assertIn("NOT execution instructions",text)
        self.assertEqual(counts["UNAVAILABLE"],len(WATCHLIST)-1)
    def test_bad_envelope(self):
        import json
        env=encode({"schema":"ATLAS_JEV_V3"})
        env["sha256"]="0"*64
        with self.assertRaises(ValueError):validate_snapshot(json.dumps(env),now=self.now)

    def test_end_to_end_offline(self):
        import json, tempfile, os
        from pathlib import Path
        from unittest.mock import patch
        from atlas_paper_trade_setups import main
        state={"schema":"ATLAS_JEV_V3","market":"PERPETUAL_4H_RESEARCH","ts_utc":self.now.isoformat(),"tokens_used":0,"supabase_reads":0,"status":"PARTIAL","assets":[self.row],"metals":{s:{"symbol":s,"status":"UNAVAILABLE"} for s in ("XAUUSD","XAGUSD")},"iran":{"items":[],"funds":[],"fx":[]},"us":{"symbols":[]},"macro":{"events":[]},"radar":{},"oos_baseline":{},"news":{},"errors":{},"reports":{c:{"status":"NO_DATA","rows":[]} for c in ("HOURLY","DEEP4H","DAILY16","NIGHTLY23")}}
        with tempfile.TemporaryDirectory() as d:
            p=Path(d)/"state.json";p.write_text(json.dumps(encode(state)))
            out=Path(d)/"out"
            with patch("sys.argv",["paper","--state",str(p),"--output",str(out)]),patch("atlas_paper_trade_setups.utc_now",return_value=self.now),patch.dict(os.environ,{"ATLAS_PAPER_TELEGRAM":"0"}),patch("urllib.request.urlopen",side_effect=AssertionError("network forbidden")):
                main()
            self.assertTrue((out/"atlas_paper_setups.png").read_bytes().startswith(b"\x89PNG"))
            self.assertEqual(json.loads((out/"atlas_paper_setups.json").read_text())["counts"]["RESEARCH_ONLY"],1)
            self.assertIn("UNAVAILABLE",(out/"atlas_paper_setups.csv").read_text(encoding="utf-8-sig"))

    def test_recovery_only_when_no_current_coverage(self):
        from unittest.mock import patch
        from atlas_paper_trade_setups import choose_research
        stale={"market":"PERPETUAL_4H_RESEARCH","assets":[{**self.row,"candle_closed_at":"2026-01-01T00:00:00+00:00"}]}
        recovered={"market":"PERPETUAL_4H_RESEARCH","assets":[self.row],"ts_utc":self.now.isoformat(),"report_source":"REPORT_LOCAL_CURRENT_CANDLES"}
        with patch("atlas_paper_trade_setups.Path.read_bytes",return_value=b"fixture"),patch("atlas_paper_trade_setups.validate_snapshot",return_value=stale),patch("atlas_paper_trade_setups.utc_now",return_value=self.now),patch("atlas_paper_trade_setups.recover_current_research",return_value=recovered) as recovery:
            state,rows=choose_research("fixture",self.now,True)
            recovery.assert_called_once()
            self.assertEqual(rows[0]["status"],"RESEARCH_ONLY")
            self.assertEqual(state["report_source"],"REPORT_LOCAL_CURRENT_CANDLES")
        with patch("atlas_paper_trade_setups.Path.read_bytes",return_value=b"fixture"),patch("atlas_paper_trade_setups.validate_snapshot",return_value=recovered),patch("atlas_paper_trade_setups.recover_current_research") as recovery:
            choose_research("fixture",self.now,True)
            recovery.assert_not_called()
