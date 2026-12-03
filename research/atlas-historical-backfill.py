#!/usr/bin/env python3
"""CoinGecko daily observed prices, not OHLC candles. No database access."""
import argparse
import datetime as dt
import os
from pathlib import Path
import re
import sys
import time
import urllib.error
import urllib.parse
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from atlas_core import get, num
from research.atlas_history_archive import archive,error_code,UTC

DAY=86400000
EXCLUDE={"USDT","USDC","DAI","FDUSD","TUSD","BUSD"}

def select_coins(catalog,limit):
    if not isinstance(catalog,list):raise ValueError("invalid catalog")
    out=[];seen=set()
    for c in catalog:
        if not isinstance(c,dict):continue
        coin=c.get("id");sym=str(c.get("symbol","")).upper()
        if not isinstance(coin,str) or not re.fullmatch(r"[a-z0-9._-]{1,120}",coin) or coin in seen or not re.fullmatch(r"[A-Z0-9._-]{1,24}",sym) or sym in EXCLUDE:continue
        seen.add(coin);out.append((coin,sym,c.get("market_cap_rank")))
        if len(out)==limit:break
    return out

def daily_points(raw,asof,days):
    points=raw.get("prices") if isinstance(raw,dict) else None
    if not isinstance(points,list):raise ValueError("missing observations")
    end=int(asof.timestamp()*1000)//DAY*DAY
    start=end-days*DAY
    found={}
    for x in points:
        if not isinstance(x,list) or len(x)!=2:continue
        ts,p=map(num,x)
        if ts is None or ts!=int(ts) or ts%DAY or not start<=ts<end or p is None or p<=0:continue
        ts=int(ts)
        if ts in found and found[ts]!=p:raise ValueError("conflicting observation")
        found[ts]=p
    if len(found)<min(20,days):raise ValueError("insufficient daily observations")
    return [[t,found[t]] for t in sorted(found)]

def catalog(read):
    key=(os.getenv("COINGECKO_API_KEY") or "").strip()
    options=[{"x-cg-demo-api-key":key},{}] if key else [{}]
    for i,headers in enumerate(options):
        try:
            rows=read("https://api.coingecko.com/api/v3/coins/markets",{"vs_currency":"usd","order":"market_cap_desc","per_page":100,"page":1,"sparkline":"false"},headers)
            if not isinstance(rows,list) or not rows:raise ValueError("empty catalog")
            return rows,headers
        except urllib.error.HTTPError as e:
            # Do not bypass an exhausted quota or geographic restriction.
            if i+1<len(options) and e.code in (400,401):continue
            raise
    raise ValueError("catalog unavailable")

def collect(asof,days,limit,read=get,sleep=time.sleep,clock=time.monotonic):
    started=clock()
    rows,headers=catalog(read);universe=select_coins(rows,limit)
    series=[];errors={}
    if not universe:raise ValueError("empty eligible universe")
    for idx,(coin,sym,rank) in enumerate(universe):
        if clock()-started>900:
            errors["remaining"]="TIME_BUDGET_"+str(len(universe)-idx);break
        try:
            raw=read("https://api.coingecko.com/api/v3/coins/"+urllib.parse.quote(coin,safe="")+"/market_chart",{"vs_currency":"usd","days":days,"interval":"daily"},headers)
            points=daily_points(raw,asof,days)
            series.append({"coin_id":coin,"symbol":sym,"rank":rank,"source":"COINGECKO_MARKET_CHART","market":"AGGREGATED_SPOT_PRICE","unit":"USD","columns":["observed_at_ms","price_usd"],"rows":points,"coverage_complete":len(points)==days})
        except Exception as exc:
            code=error_code(exc);errors[coin]=code
            if code in ("HTTP_429","HTTP_402","HTTP_403","HTTP_451"):
                errors["remaining"]="PROVIDER_RESTRICTED_"+str(len(universe)-idx-1);break
        if idx+1<len(universe):sleep(3)
    return series,errors,len(universe)

def main():
    parser=argparse.ArgumentParser()
    parser.add_argument("--output",default="history/daily-prices.jev.json")
    args=parser.parse_args()
    days=max(30,min(90,int(os.getenv("ATLAS_HISTORY_DAYS","30"))))
    limit=max(1,min(100,int(os.getenv("ATLAS_HISTORY_SYMBOLS","100"))))
    asof=dt.datetime.now(UTC)
    try:series,errors,requested=collect(asof,days,limit)
    except Exception as exc:series,errors,requested=[],{"catalog":error_code(exc)},limit
    result=archive("DAILY_SPOT_PRICE_OBSERVATIONS",series,errors,requested,asof,args.output)
    if result["status"]=="UNAVAILABLE":raise SystemExit("No usable daily series; evidence saved")

if __name__=="__main__":main()
