import unittest
from datetime import datetime, timezone
from atlas_external_evidence_gate import ExternalEvidence, validate_evidence

NOW=datetime(2026,11,8,tzinfo=timezone.utc)
def sample(**kwargs):
    x=dict(provider="monk_trade",market="us_equity",symbol="AAPL",
           asof_utc="2026-11-07T20:00:00Z",reference_id="monkql-run-1",
           status="complete")
    x.update(kwargs)
    return ExternalEvidence(**x)

class ExternalEvidenceTests(unittest.TestCase):
    def test_valid_research_never_authorizes_trade(self):
        r=validate_evidence(sample(action="BUY",confidence=90),now_utc=NOW)
        self.assertTrue(r["accepted"])
        self.assertEqual(r["action"],"WAIT")
    def test_wrong_market_rejected(self):
        with self.assertRaises(ValueError):
            validate_evidence(sample(market="crypto"),now_utc=NOW)
    def test_stale_rejected(self):
        r=validate_evidence(sample(asof_utc="2026-10-01T00:00:00Z"),now_utc=NOW)
        self.assertFalse(r["accepted"])
    def test_incomplete_rejected(self):
        self.assertEqual(validate_evidence(sample(status="partial"),now_utc=NOW)["reason"],"INCOMPLETE_SOURCE")
    def test_live_denied(self):
        self.assertEqual(validate_evidence(sample(research_only=False),now_utc=NOW)["reason"],"LIVE_PERMISSION_DENIED")
    def test_future_rejected(self):
        self.assertFalse(validate_evidence(sample(asof_utc="2026-11-09T00:00:00Z"),now_utc=NOW)["accepted"])
    def test_invalid_confidence(self):
        with self.assertRaises(ValueError):
            validate_evidence(sample(confidence=120),now_utc=NOW)


class TestJevCore(unittest.TestCase):
    def candidate(self):
        return {"executable": True, "trade_plan": {"direction": "LONG", "entry": 100, "stop_loss": 90, "tp2": 120},
                "indicators": {"rsi": 55}, "evidence": {"bull_points": 4}}

    def test_local_zero_cost_and_no_mutation(self):
        from atlas.intelligence.jev_core import judge
        from unittest.mock import patch
        c = self.candidate()
        with patch.dict("os.environ", {"ATLAS_JEV_ENABLED":"0", "TYPESAFE_API_KEY":"fake", "ATLAS_JEV_MAX_CALLS_PER_RUN":"20"}), patch("urllib.request.urlopen") as call:
            result = judge(c, fresh_closed_candle=True)
            self.assertEqual(result["local_verdict"], "PASS")
            self.assertTrue(result["shadow_only"])
            self.assertEqual(result["jev"]["status"], "DISABLED")
            call.assert_not_called()
        self.assertNotIn("jev_judge", c)

    def test_fail_closed(self):
        from atlas.intelligence.jev_core import judge
        c = self.candidate()
        self.assertIn("STALE_OR_MISSING_CANDLE", judge(c)["reason_codes"])
        c["trade_plan"]["tp2"] = 110
        self.assertIn("RR_BELOW_2", judge(c, fresh_closed_candle=True)["reason_codes"])
        c["trade_plan"]["stop_loss"] = float("nan")
        self.assertIn("INVALID_PLAN", judge(c, fresh_closed_candle=True)["reason_codes"])

    def test_remote_structured_and_budget(self):
        import json
        from atlas.intelligence import jev_core as core
        from unittest.mock import patch, MagicMock
        reply = MagicMock()
        reply.__enter__.return_value.read.return_value = json.dumps({"model":core.MODEL,"answers":{"coherence":{"noul":.9},"trap_risk":{"noul":.1}},"usage":{"input_tokens":100,"output_tokens":2}}).encode()
        core._remote.cache_clear()
        try:
            with patch.object(core, "_calls", 0), patch.dict("os.environ", {"ATLAS_JEV_ENABLED":"1","TYPESAFE_API_KEY":"fake","ATLAS_JEV_MAX_CALLS_PER_RUN":"1"}), patch("urllib.request.urlopen", return_value=reply) as call:
                c = self.candidate()
                self.assertEqual(core.judge(c, fresh_closed_candle=True)["jev"]["status"],"SHADOW_OK")
                self.assertEqual(core.judge(c, fresh_closed_candle=True)["jev"]["status"],"SHADOW_OK")
                c["indicators"]["rsi"] = 56
                self.assertEqual(core.judge(c, fresh_closed_candle=True)["jev"]["status"],"BUDGET_EXHAUSTED")
                call.assert_called_once()
        finally:
            core._remote.cache_clear()

class TestBatchedHorizonReads(unittest.TestCase):
    def test_exact_windows_batched(self):
        import runpy
        from datetime import datetime, timedelta, timezone
        from pathlib import Path
        from unittest.mock import Mock
        fn=runpy.run_path(str(Path(__file__).parent/"research/atlas-live-market-collector.py"))["horizon_prices"]
        h=datetime(2026,1,1,tzinfo=timezone.utc)
        rows=[{"captured_at":(h+timedelta(minutes=30)).isoformat(),"price":100},
              {"captured_at":(h+timedelta(hours=3)).isoformat(),"price":101},
              {"captured_at":(h+timedelta(hours=4,minutes=30)).isoformat(),"price":102}]
        read=Mock(return_value=rows)
        result=fn("BTC",[h,h,h+timedelta(hours=4),h+timedelta(hours=9)],read=read)
        self.assertEqual(read.call_count,1)
        self.assertEqual(result[h]["price"],100)
        self.assertEqual(result[h+timedelta(hours=4)]["price"],102)
        self.assertNotIn(h+timedelta(hours=9),result)

if __name__=="__main__": unittest.main()
