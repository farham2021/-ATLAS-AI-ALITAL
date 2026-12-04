"""Research-only accounting foundation. Not a live execution engine."""
from datetime import datetime, timedelta, timezone
import math

CAPITAL = 1000.0
RISK = .015
MAX_PORTFOLIO_RISK = .045
FEE = .0005
SLIPPAGE = .0004
ACCOUNTS = {
    "MAIN_ATLAS": (3, True, True, True),
    "SHADOW_A": (3, False, False, True),
    "SHADOW_B": (3, False, True, True),
    "SHADOW_C": (1, True, True, False),
}

def size(equity, entry, stop, available_margin, leverage, side):
    if not all(math.isfinite(x) and x > 0 for x in (equity, entry, stop, available_margin, leverage)):
        return 0.0
    if side not in ("LONG", "SHORT") or (side == "LONG" and stop >= entry) or (side == "SHORT" and stop <= entry):
        return 0.0
    exit_price = stop * (1-SLIPPAGE if side == "LONG" else 1+SLIPPAGE)
    unit_risk = abs(entry-exit_price) + FEE*(entry+exit_price)
    return min(equity*RISK/unit_risk, available_margin/(entry/leverage+entry*FEE))

def net_trade_pnl(side, entry, fills, entry_fee, funding):
    if side not in ("LONG", "SHORT"):
        raise ValueError("invalid side")
    direction = 1 if side == "LONG" else -1
    return sum(direction*(price-entry)*qty-fee for price,qty,fee in fills)-entry_fee-funding

def deadline(start):
    if start.tzinfo is None:
        raise ValueError("timezone required")
    return start.astimezone(timezone.utc)+timedelta(days=14)

def self_test():
    assert abs(net_trade_pnl("LONG",100,[(110,0.5,.0275),(100,0.5,.025)],.05,.1)-4.7975)<1e-9
    assert size(1000,100,101,1000,3,"LONG")==0
    assert 0<size(1000,100,98,1000,3,"LONG")<7.5
    assert deadline(datetime(2026,12,4,tzinfo=timezone.utc)).day==18

if __name__ == "__main__":
    import sys
    if sys.argv[1:] != ["--self-test"]:
        raise SystemExit("RESEARCH FOUNDATION ONLY: execution adapter not validated")
    self_test()
    print("ACCOUNTING_SELF_TEST_OK")
