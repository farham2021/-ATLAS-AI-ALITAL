import datetime as dt
import unittest
from unittest.mock import patch
from urllib.error import HTTPError
from atlas_core import UTC, MS, perp, perp_bars, timeframe_observation, alternate_derivative, iran_fx_fallback, cg_market_rows, spot_fallback, CG, OKX

class WaterfallTests(unittest.TestCase):
    def setUp(self):
        self.now=dt.datetime(2026,1,1,4,30,tzinfo=UTC)
        self.ms=int(self.now.timestamp()*1000)
    def rows(self,step):
        end=self.ms//step*step
        return [[str(end-(260-i)*step),"100","102","98","100","10","1000"] for i in range(261)]
    def test_bybit_fallback_and_closed_bars(self):
        def read(url,params):
            if url==OKX:raise HTTPError(url,451,"restricted",{},None)
            self.assertIn("bybit",url)
            step={"240":MS,"D":86400000,"60":3600000}[params["interval"]]
            rows=self.rows(step)
            rows[-1][4]="999" # unclosed, must not be used
            return {"retCode":0,"result":{"symbol":params["symbol"],"category":"linear","list":list(reversed(rows))}}
        a=perp("BTC",self.now,read)
        self.assertEqual(a["source"],"BYBIT_LINEAR")
        self.assertEqual(a["provider_attempts"]["OKX_SWAP"],"HTTP_451")
        self.assertEqual(a["price"],100)
        self.assertEqual(timeframe_observation("BTC","1Dutc",self.now,read,a["source"])["source"],a["source"])
    def test_binance_fallback(self):
        def read(url,params):
            if "binance" not in url:raise HTTPError(url,403,"blocked",{},None)
            return [r[:6]+[str(int(r[0])+MS-1),r[6]] for r in self.rows(MS)]
        a=perp("ETH",self.now,read)
        self.assertEqual(a["source"],"BINANCE_FAPI")
        self.assertEqual(a["price"],100)
    def test_gap_rejected(self):
        def read(url,params):
            rows=self.rows(MS);rows.pop(200)
            return {"retCode":0,"result":{"symbol":"BTCUSDT","category":"linear","list":rows}}
        with self.assertRaises(ValueError):perp_bars("BTC","4H",self.now,read,"BYBIT_LINEAR")
    def test_venue_derivatives(self):
        def read(url,params):
            return {"retCode":0,"time":self.ms,"result":{"list":[{"symbol":"BTCUSDT","openInterestValue":"123456","fundingRate":"0.0004","nextFundingTime":str(self.ms+MS)}]}}
        a=alternate_derivative("BTC","BYBIT_LINEAR",self.now,read)
        self.assertEqual(a["source"],"BYBIT_LINEAR")
        self.assertEqual(a["status"],"OK")
        self.assertEqual(a["crowding"],"CROWDED_LONG")
        self.assertEqual(a["open_interest_usd"],123456)
    def test_nobitex_units_and_gold(self):
        def read(url,params):
            return {"status":"ok","lastTradePrice":"1500000","lastUpdate":str(self.ms)}
        a=iran_fx_fallback({"fx":[],"errors":{}},{"XAUUSD":{"status":"OK","unit":"USDT/troy oz (perpetual; NOT spot)","latest_price":2400,"source":"OKX perpetual","latest_at":self.now.isoformat()}},self.now,read)
        self.assertEqual(a["fx"][0]["price_toman"],150000)
        self.assertAlmostEqual(a["fx"][1]["price_toman"],2400/31.1034768*.75*150000)
        self.assertEqual(a["fx_status"],"PARTIAL")
        self.assertTrue(a["fx"][1]["derived"])
    def test_wallex_units(self):
        def read(url,params):
            if "nobitex" in url:raise HTTPError(url,403,"blocked",{},None)
            return {"success":True,"result":{"symbols":{"USDTTMN":{"symbol":"USDTTMN","stats":{"lastPrice":"150000"}}}}}
        a=iran_fx_fallback({"fx":[]},{},self.now,read)
        self.assertEqual(a["fx"][0]["price_toman"],150000)
        self.assertEqual(a["fx"][0]["source"],"WALLEX")
        self.assertNotIn("USD_IRR",[x["symbol"] for x in a["fx"]])
    def test_cg_key_fallback_and_spot_only(self):
        def read(url,params,headers):
            if headers:raise HTTPError(url,401,"bad key",{},None)
            return [{"id":"bitcoin","symbol":"btc","current_price":100,"last_updated":self.now.isoformat()}]
        with patch.dict("os.environ",{"COINGECKO_API_KEY":"fixture","COINGECKO_PRO_API_KEY":""}):
            self.assertEqual(len(cg_market_rows({},read)),1)
            rows=spot_fallback(["BTC"],None,self.now,read)
        self.assertEqual(rows[0]["market"],"SPOT_ONLY")
        self.assertEqual(rows[0]["side"],"WAIT")
        self.assertNotIn("entry",rows[0])
