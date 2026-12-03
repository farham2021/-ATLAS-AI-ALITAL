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

    def test_reserve_does_not_change_rank(self):
        now=dt.datetime(2026,1,1,tzinfo=UTC)
        rows=[dict(id=str(i),symbol="X"+str(i),name="X",current_price=10,market_cap_rank=i,last_updated=now.isoformat()) for i in range(1,61)]
        rows[7]["current_price"]=None
        result=top50(now,lambda *args:rows)
        self.assertEqual(len(result["items"]),49)
        self.assertEqual(result["missing_ranks"],[8])
        self.assertEqual(result["reserve_items"][0]["rank"],51)
        self.assertTrue(result["reserve_items"][0]["reserve"])
    def test_gate_observation_only(self):
        from atlas_core import perp,MS
        from urllib.error import HTTPError
        now=dt.datetime(2026,1,1,4,30,tzinfo=UTC)
        end=int(now.timestamp()*1000)//MS*MS
        def read(url,params):
            if "gateio" not in url:raise HTTPError(url,403,"blocked",{},None)
            self.assertEqual(params["contract"],"CAKE_USDT")
            return [{"t":(end-i*MS)//1000,"o":"100","h":"102","l":"98","c":"101","sum":"1000"} for i in range(260)]
        r=perp("CAKE",now,read)
        self.assertEqual(r["source"],"GATE_USDT")
        self.assertEqual(r["side"],"WAIT")
        self.assertEqual(r["research_mode"],"OBSERVATION_ONLY")
    def test_short_daily_explicit_ema50(self):
        from atlas_core import timeframe_observation
        now=dt.datetime(2026,1,1,4,30,tzinfo=UTC)
        end=int(now.timestamp()*1000)//86400000*86400000
        rows=[[str(end-i*86400000),"100","102","98","101","1","1","100","1"] for i in range(1,61)]
        r=timeframe_observation("TON","1Dutc",now,lambda *a:{"code":"0","data":rows})
        self.assertEqual(r["status"],"SHORT_HISTORY")
        self.assertEqual(r["ema_period"],50)
        self.assertIsNone(r["ema200"])
    def test_reference_fx_not_cash(self):
        from atlas_core import iran_fx_fallback
        now=dt.datetime(2026,1,1,tzinfo=UTC)
        def read(url,params):
            if "nobitex" in url:return {"status":"ok","lastTradePrice":"1500000","lastUpdate":str(int(now.timestamp()*1000))}
            return [{"base":"USD","quote":q,"rate":r,"date":"2026-01-01"} for q,r in (("EUR",.9),("AED",3.67),("TRY",40))]
        result=iran_fx_fallback({"fx":[],"errors":{}},{},now,read,{"items":[{"id":"tether","price_usd":.99,"price_at":now.isoformat()}]})
        rows={r["symbol"]:r for r in result["fx"]}
        self.assertNotIn("USD_IRR",rows)
        self.assertAlmostEqual(rows["EUR_PROXY"]["price_toman"],150000/.99/.9)
        self.assertEqual(result["fx_status"],"PARTIAL")
    def test_telegram_public_evidence(self):
        from atlas_core import read_report_receipt
        import tempfile,json
        from pathlib import Path
        now=dt.datetime(2026,1,1,tzinfo=UTC)
        with tempfile.TemporaryDirectory() as d:
            p=Path(d)/"receipt.json";p.write_text(json.dumps({"status":"API_ACKNOWLEDGED","snapshot_at":now.isoformat(),"acknowledged_at":now.isoformat(),"accepted_messages":3,"run_id":"123","message_id":88,"chat_id":999}))
            result=read_report_receipt(p,now)
            self.assertEqual(result["accepted_messages"],3)
            self.assertNotIn("chat_id",result)
            self.assertNotIn("message_id",result)

    def test_exact_brs_symbols_units_and_time(self):
        from atlas_core import brs_exact_quotes
        now=dt.datetime(2026,1,1,4,30,tzinfo=UTC)
        def row(sym,p,unit="تومان",ts=None):return {"symbol":sym,"price":p,"unit":unit,"time_unix":now.timestamp() if ts is None else ts}
        rows,rejected=brs_exact_quotes({"currency":[row("USD",150000),row("USDT_IRT",151000),row("EUR",170000),row("TRY",4000,ts=now.timestamp()-90000)],"gold":[row("IR_GOLD_18K",15000000),row("IR_COIN_EMAMI",0),row("IR_COIN_HALF",50000000,"ریال")]},now)
        data={x["symbol"]:x for x in rows}
        self.assertEqual(data["USDT_IRR"]["price"],1510000)
        self.assertEqual(data["COIN_HALF"]["price"],50000000)
        self.assertNotIn("USD_IRR",data)
        self.assertEqual(data["USD_BRS_QUOTE"]["price"],1500000)
        self.assertEqual(rejected["TRY"],"STALE_VENDOR_TIMESTAMP")
        self.assertEqual(rejected["IR_COIN_EMAMI"],"NONPOSITIVE_OR_INVALID_PRICE")
    def test_gram_migration_identity(self):
        from atlas_core import WATCHLIST,CG_WATCH_IDS,perp_instrument
        self.assertIn("GRAM",WATCHLIST)
        self.assertNotIn("TON",WATCHLIST)
        self.assertEqual(CG_WATCH_IDS["GRAM"],"the-open-network")
        self.assertEqual(perp_instrument("GRAM","OKX_SWAP"),"GRAM-USDT-SWAP")
