import datetime as dt
import unittest
from atlas_core import UTC,top50,public_observations
class PublicCoverageTests(unittest.TestCase):
    def test_partial_ranking(self):
        now=dt.datetime(2026,1,1,tzinfo=UTC)
        rows=[dict(id=str(i),symbol="X"+str(i),name="X",current_price=10,market_cap_rank=i,last_updated=now.isoformat()) for i in range(1,51)]
        rows[4]["current_price"]=None
        result=top50(now,lambda *args:rows)
        self.assertEqual(result["status"],"PARTIAL")
        self.assertEqual(result["missing_ranks"],[5])
        self.assertEqual(len(result["items"]),49)
        self.assertEqual(result["items"][4]["rank"],6)
        self.assertIsNone(result["items"][0]["price_change_24h"])
    def test_watch_and_alert_provenance(self):
        now=dt.datetime(2026,1,1,tzinfo=UTC)
        a=dict(symbol="BTC",source="OKX_SWAP",side="WAIT",rsi=25,price=100,candle_closed_at=now.isoformat(),crowding="CROWDED_SHORT",fr_pct=-.05,funding_observed_at=now.isoformat(),derivatives_source="OKX_SWAP")
        result=public_observations([a],{"items":[]},now)
        self.assertEqual(result["watch"][0]["side"],"WATCH")
        self.assertFalse(result["candidates"])
        self.assertEqual(result["alerts"][0]["delivery"],"UNVERIFIED")
        self.assertNotIn("entry",result["watch"][0])
