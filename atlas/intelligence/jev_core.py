"""Compact ATLAS decision contract: deterministic gates + optional Jev shadow.
No database access, orders, Telegram, or automatic paid requests.
"""
import hashlib
import json
import math
import os
import urllib.request
from functools import lru_cache

MODEL = "jev-1.14.0"
VERSION = "atlas-jev-shadow-v1"
QUESTIONS = {
    "coherence": {"type": "noul", "instructions": "Do the supplied numeric indicators support the candidate direction without a material contradiction? Missing evidence is not support."},
    "trap_risk": {"type": "noul", "instructions": "Do supplied indicators suggest a false breakout or conflicting trend? Assess evidence, not future profit."},
}
_calls = 0

def _number(value):
    if isinstance(value, bool):
        return None
    try:
        n = float(value)
        return n if math.isfinite(n) else None
    except (TypeError, ValueError, OverflowError):
        return None

def _compact(values, keys):
    return {k: _number(values.get(k)) for k in keys}

def _limit():
    try:
        return max(0, min(20, int(os.getenv("ATLAS_JEV_MAX_CALLS_PER_RUN", "0"))))
    except ValueError:
        return 0

@lru_cache(maxsize=128)
def _remote(state_json, model, key):
    global _calls
    if _calls >= _limit():
        return {"status": "BUDGET_EXHAUSTED"}
    _calls += 1
    try:
        body = json.dumps({"model": model, "state": json.loads(state_json),
                           "questions": QUESTIONS}, allow_nan=False, separators=(",", ":")).encode()
        req = urllib.request.Request("https://api.typesafe.ai/v1/systemone", data=body,
              headers={"Authorization": "Bearer " + key, "Content-Type": "application/json"}, method="POST")
        with urllib.request.urlopen(req, timeout=8) as response:
            result = json.loads(response.read(65536))
        if result.get("model") != model:
            raise ValueError("model mismatch")
        answers = {}
        for name in QUESTIONS:
            n = _number(result["answers"][name]["noul"])
            if n is None or not 0 <= n <= 1:
                raise ValueError("invalid probability")
            answers[name] = n
        usage = result.get("usage") or {}
        return {"status": "SHADOW_OK", "probabilities": answers,
                "input_tokens": _number(usage.get("input_tokens")),
                "output_tokens": _number(usage.get("output_tokens"))}
    except Exception as exc:
        # Do not log request content, credentials, or raw provider errors.
        return {"status": "UNAVAILABLE", "error_type": type(exc).__name__}

def judge(opportunity, *, fresh_closed_candle=False):
    """Return research-only verdict. Never promote, trade, or replace existing gates."""
    p = opportunity.get("trade_plan") or {}
    side = p.get("direction")
    entry, stop, target = (_number(p.get(k)) for k in ("entry", "stop_loss", "tp2"))
    reasons = []
    rr = None
    if not fresh_closed_candle:
        reasons.append("STALE_OR_MISSING_CANDLE")
    if side not in ("LONG", "SHORT") or any(v is None or v <= 0 for v in (entry, stop, target)):
        reasons.append("INVALID_PLAN")
    elif side == "LONG" and stop < entry < target:
        rr = (target - entry) / (entry - stop)
    elif side == "SHORT" and target < entry < stop:
        rr = (entry - target) / (stop - entry)
    else:
        reasons.append("INVALID_PRICE_ORDER")
    if rr is not None and (not math.isfinite(rr) or rr + 1e-8 < 2):
        reasons.append("RR_BELOW_2")
    if opportunity.get("executable") is not True:
        reasons.append("NOT_EXECUTABLE")
    result = {"version": VERSION, "shadow_only": True, "local_verdict": "REJECT" if reasons else "PASS",
              "reason_codes": reasons, "rr": round(rr, 6) if rr is not None and math.isfinite(rr) else None,
              "jev": {"status": "SKIPPED_LOCAL_GATE" if reasons else "DISABLED"}}
    if reasons:
        return result
    key = os.getenv("TYPESAFE_API_KEY", "").strip()
    if os.getenv("ATLAS_JEV_ENABLED", "0") != "1" or not key or not _limit():
        return result
    # Public market numbers only; no raw candles, news text, secrets, user or account data.
    state = {"side": side, "rr": result["rr"],
             "indicators": _compact(opportunity.get("indicators") or {}, ("ema_fast", "ema_slow", "rsi", "atr", "macd_hist", "volume_ratio")),
             "evidence": _compact(opportunity.get("evidence") or {}, ("bull_points", "bear_points", "derivatives_adjustment"))}
    compact = json.dumps(state, sort_keys=True, separators=(",", ":"), allow_nan=False)
    result["evidence_hash"] = hashlib.sha256(compact.encode()).hexdigest()
    result["jev"] = dict(_remote(compact, MODEL, key))
    return result
