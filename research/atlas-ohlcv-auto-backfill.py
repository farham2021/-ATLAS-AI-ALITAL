#!/usr/bin/env python3
"""Canonical closed perpetual bars archive; no Supabase, never blend venues."""
import argparse
import datetime as dt
import os
from pathlib import Path
import sys
from concurrent.futures import ThreadPoolExecutor
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from atlas_core import WATCHLIST, PERP_PROVIDERS, perp_bars, perp_instrument, get
from research.atlas_history_archive import archive,error_code,UTC

def collect(asof,symbols,read=get):
    # Keep both timeframes on the same venue. No spot fallback.
    def one(sym):
        failures={}
        for venue in PERP_PROVIDERS:
            try:
                a=perp_bars(sym,"4H",asof,read,venue)
                b=perp_bars(sym,"1Dutc",asof,read,venue)
                result=[]
                for tf,rows in (("4h",a),("1d",b)):
                    result.append({"symbol":sym,"source":venue,"instrument":perp_instrument(sym,venue),"market":"LINEAR_USDT_PERPETUAL","timeframe":tf,"columns":["open_at_ms","open","high","low","close","quote_turnover"],"unit":"USDT","rows":rows,"coverage_complete":len(rows)==250})
                return result,{}
            except Exception as exc:failures[venue]=error_code(exc)
        return [],{sym:failures}
    series=[];errors={}
    with ThreadPoolExecutor(max_workers=3) as pool:
        for rows,issues in pool.map(one,symbols):
            series.extend(rows);errors.update(issues)
    return series,errors,2*len(symbols)

def main():
    parser=argparse.ArgumentParser()
    parser.add_argument("--output",default="history/closed-perp.jev.json")
    args=parser.parse_args()
    limit=max(1,min(len(WATCHLIST),int(os.getenv("ATLAS_CANDLE_SYMBOL_LIMIT",str(len(WATCHLIST))))))
    asof=dt.datetime.now(UTC)
    series,errors,requested=collect(asof,WATCHLIST[:limit])
    result=archive("CLOSED_PERPETUAL_OHLCV",series,errors,requested,asof,args.output)
    if result["status"]=="UNAVAILABLE":raise SystemExit("No usable closed perpetual series; evidence saved")
if __name__=="__main__":main()
