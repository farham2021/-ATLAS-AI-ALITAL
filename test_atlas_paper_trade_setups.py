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
