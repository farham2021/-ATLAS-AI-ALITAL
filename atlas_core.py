"""ATLAS JEV = JSON Event state, deterministic, no LLM or Supabase access.
Public-only data. Reuse the canonical perpetual and macro calculations.
"""
import argparse
import email.utils
import xml.etree.ElementTree as ET
import datetime as dt
import hashlib
import json
import math
import os
import re
import tempfile
import time
import urllib.parse
import urllib.error
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from atlas_futures_v2 import MS, candles, indicators, make_setup
from atlas_macro_events import collect_macro_snapshot

WATCHLIST = ("BTC","ETH","BNB","ADA","SUI","SOL","LINK","DOGE","CAKE","XRP","TRX","GRAM","HYPE","RENDER","DOT","HBAR","MON","ZEC","AAVE","LAB","POL")
CG = "https://api.coingecko.com/api/v3/coins/markets"
OKX = "https://www.okx.com/api/v5/market/candles"
VERSION = "ATLAS_JEV_V3"
UTC = dt.timezone.utc

def utc_now():
    return dt.datetime.now(UTC)

def iso(t):
    return t.isoformat()

def num(v):
    if isinstance(v,bool):
        return None
    try:
        x=float(v)
        return x if math.isfinite(x) else None
    except (ValueError,TypeError,OverflowError):
        return None

def judge(opportunity, *, fresh_closed_candle=False):
    """Return research-only verdict. Never promote, trade, or replace existing gates."""
    p = opportunity.get("trade_plan") or {}
    side = p.get("direction")
    entry, stop, target = (num(p.get(k)) for k in ("entry", "stop_loss", "tp2"))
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
    result = {"version": "atlas-jev-deterministic-v3", "shadow_only": True, "local_verdict": "REJECT" if reasons else "PASS",
              "reason_codes": reasons, "rr": round(rr, 6) if rr is not None and math.isfinite(rr) else None,
              "jev": {"status": "SKIPPED_LOCAL_GATE" if reasons else "LOCAL_ONLY"}}
    result["tokens_used"] = 0
    return result

def get(url, params, headers=None):
    req=urllib.request.Request(url+"?"+urllib.parse.urlencode(params),headers={"Accept":"application/json","User-Agent":"ATLAS-JEV/3.0",**(headers or {})})
    with urllib.request.urlopen(req,timeout=12) as res:
        data=res.read(2_000_001)
    if len(data)>2_000_000:
        raise ValueError("provider payload too large")
    return json.loads(data)

def cg_market_rows(params,read=get):
    key=(os.getenv("COINGECKO_API_KEY") or os.getenv("CG_API_KEY") or "").strip()
    pro=(os.getenv("COINGECKO_PRO_API_KEY") or "").strip()
    options=[]
    if pro:options.append(("https://pro-api.coingecko.com/api/v3/coins/markets",{"x-cg-pro-api-key":pro}))
    if key:options.append((CG,{"x-cg-demo-api-key":key}))
    options.append((CG,{}))
    for url,headers in options:
        try:
            rows=read(url,params,headers)
            if isinstance(rows,list) and rows:return rows
        except Exception:pass
    raise ValueError("CoinGecko unavailable")

CG_WATCH_IDS={"BTC":"bitcoin","ETH":"ethereum","BNB":"binancecoin","ADA":"cardano","SUI":"sui","SOL":"solana","LINK":"chainlink","DOGE":"dogecoin","CAKE":"pancakeswap-token","XRP":"ripple","TRX":"tron","GRAM":"the-open-network","HYPE":"hyperliquid","RENDER":"render-token","DOT":"polkadot","HBAR":"hedera-hashgraph","MON":"monad","ZEC":"zcash","AAVE":"aave","POL":"polygon-ecosystem-token"}
def spot_fallback(symbols,ranking,now,read=get):
    """Spot context only; no volume, funding or trade levels invented."""
    found={}
    for a in (ranking or {}).get("items",[]):
        sym=a.get("symbol")
        if sym in symbols and a.get("id")==CG_WATCH_IDS.get(sym):
            found[sym]={"symbol":sym,"price_usd":a["price_usd"],"price_at":a["price_at"],"source":"CoinGecko","market":"SPOT_ONLY","side":"WAIT"}
    ids={CG_WATCH_IDS[s]:s for s in symbols if s not in found and s in CG_WATCH_IDS}
    if ids:
        try:
            rows=cg_market_rows({"vs_currency":"usd","ids":",".join(ids),"per_page":len(ids),"sparkline":"false"},read)
            for x in rows:
                sym=ids.get(x.get("id"));p=num(x.get("current_price"))
                if not sym or str(x.get("symbol","")).upper()!=sym or p is None or p<=0:continue
                try:
                    t=dt.datetime.fromisoformat(x["last_updated"].replace("Z","+00:00"))
                    if not -300<=(now-t).total_seconds()<=3600:continue
                except Exception:continue
                found[sym]={"symbol":sym,"price_usd":p,"price_at":iso(t),"source":"CoinGecko","market":"SPOT_ONLY","side":"WAIT"}
        except Exception:pass
    return list(found.values())

def top50(now, read=get):
    params={"vs_currency":"usd","order":"market_cap_desc","per_page":60,"page":1,"sparkline":"false","price_change_percentage":"24h"}
    rows=cg_market_rows(params,read)
    result=[];ids=set();ranks=set();rejected={}
    for i,x in enumerate(rows[:60]):
        try:
            symbol=str(x.get("symbol","")).upper();cid=str(x.get("id",""));p=num(x.get("current_price"));rank=x.get("market_cap_rank")
            updated=dt.datetime.fromisoformat(str(x.get("last_updated","")).replace("Z","+00:00"))
            age=(now-updated).total_seconds()
            if not cid or cid in ids or not re.fullmatch(r"[A-Z0-9._-]{1,24}",symbol) or p is None or p<=0 or type(rank) is not int or not 1<=rank<=60 or rank in ranks or not -300<=age<=3600:raise ValueError("invalid row")
            ids.add(cid);ranks.add(rank)
            result.append({"rank":rank,"id":cid,"symbol":symbol,"name":str(x.get("name",symbol))[:100],"price_usd":p,"market_cap_rank":rank,"price_change_24h":num(x.get("price_change_percentage_24h")),"decision":"WAIT","direction":None,"entry":None,"sl":None,"tp1":None,"tp2":None,"rr":None,"reasons":["Public spot price only; no verified canonical spot setup in this independent feed."],"signal_at":None,"price_source":"CoinGecko","price_at":iso(updated),"signal_source":None,"chart":None})
        except (ValueError,TypeError,AttributeError,OverflowError):
            rejected[str(i+1)]="INVALID_OR_STALE_ROW"
    if not result:raise ValueError("no valid ranking rows")
    result.sort(key=lambda x:x["rank"])
    primary=[x for x in result if x["rank"]<=50];reserve=[{**x,"reserve":True} for x in result if x["rank"]>50][:50-len(primary)]
    if not primary:raise ValueError("no valid top 50 rows")
    result=primary
    return {"reserve_items":reserve,"checked_at":iso(now),"ranking_source":"CoinGecko","status":"OK" if len(result)==50 else "PARTIAL","missing_ranks":sorted(set(range(1,51))-ranks),"rejected":rejected,"timeframe":"4h","signal_data_available":False,"items":result,"eligible":0,"paper_only":True,"method":"Spot ranking only; separate venue-labelled perpetual research below."}

def public_observations(assets,liquidity,now):
    """Research only. WATCH is not a trigger or an executable setup."""
    def recent(t,hours):
        try:return -300<=(now-dt.datetime.fromisoformat(t.replace("Z","+00:00"))).total_seconds()<=hours*3600
        except (ValueError,TypeError,AttributeError):return False
    candidates=[];watch=[];alerts=[]
    for a in assets:
        if not recent(a.get("candle_closed_at"),5):continue
        side=a.get("side");e,sl,t1,t2=[num(a.get(k)) for k in ("entry","sl","tp1","tp2")]
        valid=all(v is not None and v>0 for v in (e,sl,t1,t2)) and (sl<e<t1<t2 if side=="LONG" else t2<t1<e<sl if side=="SHORT" else False)
        base={k:a.get(k) for k in ("symbol","source","price","rsi","d1_trend","h4_trend","candle_closed_at","mtf_aligned")}
        if valid and abs(t2-e)/abs(e-sl)>=2:
            candidates.append({**base,"side":side,"status":"RESEARCH_ONLY","entry":e,"sl":sl,"tp1":t1,"tp2":t2})
        elif side=="WAIT" and num(a.get("rsi")) is not None:
            watch.append({**base,"side":"WATCH","status":"OBSERVATION_ONLY","note":"No confirmed trigger; RSI context only"})
        fr=num(a.get("fr_pct"))
        if a.get("crowding") in ("CROWDED_LONG","CROWDED_SHORT") and fr is not None and recent(a.get("funding_observed_at"),2):
            alerts.append({"symbol":a["symbol"],"type":a["crowding"],"source":a.get("derivatives_source"),"timestamp":a["funding_observed_at"],"timeframe":"funding","fr_pct":fr,"status":"OBSERVED","delivery":"UNVERIFIED"})
    for r in liquidity.get("items",[]):
        tf=r.get("timeframe")
        if r.get("alert") is not True or tf not in ("1h","4h") or not recent(r.get("candle_close"),2 if tf=="1h" else 5):continue
        if r.get("direction") not in ("LONG","SHORT"):continue
        alerts.append({"symbol":r["symbol"],"type":"LIQUIDITY_"+str(r.get("status")),"source":r.get("venue"),"timestamp":r["candle_close"],"timeframe":tf,"direction":r["direction"],"status":"OBSERVED","delivery":(r.get("delivery") or {}).get("status","UNVERIFIED"),"acknowledged_at":(r.get("delivery") or {}).get("acknowledged_at"),"delivery_run_id":(r.get("delivery") or {}).get("run_id")})
    watch.sort(key=lambda x:(-abs(x["rsi"]-50),x["symbol"]))
    return {"candidates":candidates,"watch":watch[:5],"alerts":alerts,"status":"OBSERVED","method":"Watch ranked by RSI deviation only, not entry proximity or probability."}

PERP_PROVIDERS=("OKX_SWAP","BYBIT_LINEAR","GATE_USDT","BINANCE_FAPI")
def perp_instrument(symbol,source):
    return symbol+"-USDT-SWAP" if source=="OKX_SWAP" else symbol+"_USDT" if source=="GATE_USDT" else symbol+"USDT"

def perp_bars(symbol,bar,now,read,source,min_bars=220):
    step={"4H":MS,"1H":3600000,"1Dutc":86400000}[bar]
    asof=int(now.timestamp()*1000);end=asof//step*step
    inst=perp_instrument(symbol,source)
    if source=="OKX_SWAP":
        d=read(OKX,{"instId":inst,"bar":bar,"limit":260})
        if d.get("code")!="0":raise ValueError("provider")
        raw=[[*r[:5],r[7]] for r in d.get("data",[]) if len(r)>=9 and str(r[8])=="1"]
    elif source=="BYBIT_LINEAR":
        d=read("https://api.bybit.com/v5/market/kline",{"category":"linear","symbol":inst,"interval":{"4H":"240","1H":"60","1Dutc":"D"}[bar],"limit":260})
        result=d.get("result") or {}
        if d.get("retCode")!=0 or result.get("symbol")!=inst or result.get("category")!="linear":raise ValueError("provider")
        raw=[[*r[:5],r[6]] for r in result.get("list",[]) if len(r)>=7]
    elif source=="GATE_USDT":
        d=read("https://api.gateio.ws/api/v4/futures/usdt/candlesticks",{"contract":inst,"interval":{"4H":"4h","1H":"1h","1Dutc":"1d"}[bar],"limit":260})
        if not isinstance(d,list):raise ValueError("provider")
        raw=[[float(r["t"])*1000,r["o"],r["h"],r["l"],r["c"],r["sum"]] for r in d if isinstance(r,dict) and all(k in r for k in ("t","o","h","l","c","sum"))]
    elif source=="BINANCE_FAPI":
        d=read("https://fapi.binance.com/fapi/v1/klines",{"symbol":inst,"interval":{"4H":"4h","1H":"1h","1Dutc":"1d"}[bar],"limit":260})
        if not isinstance(d,list):raise ValueError("provider")
        raw=[[*r[:5],r[7]] for r in d if len(r)>=8 and int(r[6])==int(r[0])+step-1 and int(r[6])<asof]
    else:raise ValueError("unsupported venue")
    rows={}
    for r in raw:
        t=num(r[0]);o,h,l,p,v=map(num,r[1:6])
        if t is None or t!=int(t) or t<=0 or t%step or t+step>end or any(x is None for x in (o,h,l,p,v)) or not (0<l<=min(o,p)<=max(o,p)<=h) or v<0:continue
        row=(int(t),o,h,l,p,v)
        if int(t) in rows and rows[int(t)]!=row:raise ValueError("conflicting duplicate")
        rows[int(t)]=row
    bars=sorted(rows.values())[-250:]
    if len(bars)<min_bars or bars[-1][0]+step!=end or any(y[0]-x[0]!=step for x,y in zip(bars,bars[1:])):raise ValueError("stale, insufficient or noncontiguous")
    return bars

def perp(symbol,now,read=get):
    attempts={}
    for source in PERP_PROVIDERS:
        try:
            bars=perp_bars(symbol,"4H",now,read,source)
            x=indicators(bars)
            setup=None if source=="GATE_USDT" else make_setup(symbol,source,bars,int(now.timestamp()*1000))
            out={"symbol":symbol,"instrument":perp_instrument(symbol,source),"source":source,"provider_attempts":attempts,"candle_closed_at":iso(dt.datetime.fromtimestamp((bars[-1][0]+MS)/1000,UTC)),"price":x["price"],"rsi":x["rsi14"],"ema200":x["ema200"],"atr14":x["atr14"],"percent_b":x["percent_b"],"change_4h_pct":100*(bars[-1][4]/bars[-2][4]-1),"research_mode":"OBSERVATION_ONLY" if source=="GATE_USDT" else "RESEARCH_ONLY","side":"WAIT","entry":None,"sl":None,"tp1":None,"tp2":None,"rr":None,"paper_only":True}
            if setup:
                e,sl,t1,t2=(setup[k] for k in ("entry","sl","tp1","tp2"))
                rr=abs(t2-e)/abs(e-sl) if e!=sl else 0
                side=setup["side"]
                valid=(sl<e<t1<t2 if side=="LONG" else t2<t1<e<sl if side=="SHORT" else False)
                if valid and rr>=2 and min(e,sl,t1,t2)>0:
                    out.update(side=side,entry=e,sl=sl,tp1=t1,tp2=t2,rr=rr,signal_id=setup["id"] if source=="OKX_SWAP" else hashlib.sha256((setup["id"]+"|"+source).encode()).hexdigest()[:32],model_version=setup["model_version"])
            return out
        except Exception as exc:
            attempts[source]="HTTP_"+str(exc.code) if isinstance(exc,urllib.error.HTTPError) else type(exc).__name__
    raise ValueError("PERP_UNAVAILABLE:"+",".join(k+"="+v for k,v in attempts.items()))

# Public futures proxies, never represented as spot or Iranian retail prices.
METAL_FUTURES={"XAUUSD":("GC=F","USD/troy oz"),"XAGUSD":("SI=F","USD/troy oz"),"COPPER":("HG=F","USD/lb")}

def metal_history(symbol,now,read=get):
    ticker,unit=METAL_FUTURES[symbol]
    payload=None
    for host in ("query1.finance.yahoo.com","query2.finance.yahoo.com"):
        try:
            candidate=read("https://"+host+"/v8/finance/chart/"+urllib.parse.quote(ticker,safe=""),{"interval":"1h","range":"1mo","events":"history"},{"User-Agent":"Mozilla/5.0 ATLAS-JEV"})
            r=candidate["chart"]["result"][0]
            if r.get("meta",{}).get("symbol")!=ticker or r["meta"].get("currency")!="USD":
                raise ValueError("unexpected instrument or currency")
            payload=r;break
        except Exception:
            continue
    if payload is None:raise ValueError("metal provider unavailable")
    closes=payload["indicators"]["quote"][0]["close"]
    now_s=now.timestamp()
    points={}
    for t,p in zip(payload.get("timestamp",[]),closes):
        t=num(t);p=num(p)
        if t is not None and p is not None and p>0 and t+3600<=now_s:
            points[t+3600]=p
    rows=sorted(points.items())
    if not rows:raise ValueError("no closed observations")
    newest,p=rows[-1]
    stale=now_s-newest>4*3600
    changes=[]
    for h in (1,4,12,24,168):
        target=newest-h*3600
        prev=next(((t,v) for t,v in reversed(rows) if t<=target),None)
        if not prev or target-prev[0]>max(3600,h*3600*.35):
            changes.append({"hours":h,"status":"insufficient_history"});continue
        pct=round((p/prev[1]-1)*100,3)
        changes.append({"hours":h,"status":"observed","change_pct":pct,"direction":"up" if pct>.15 else "down" if pct<-.15 else "flat","reference_at":iso(dt.datetime.fromtimestamp(prev[0],UTC))})
    return {"symbol":symbol,"instrument":ticker,"source":"Yahoo Finance / COMEX futures proxy","proxy":True,"latest_price":p,"unit":unit+" (futures proxy; NOT spot)","latest_at":iso(dt.datetime.fromtimestamp(newest,UTC)),"sample_count":len(rows),"coverage_hours":round((newest-rows[0][0])/3600,1),"changes":changes,"stale":stale,"mtf":None,"status":"STALE" if stale else "OK"}

# Public metal contracts; USDT quote is not a cash USD spot quote.
def okx_metal(symbol,now,read=get):
    base={"XAUUSD":"XAU","XAGUSD":"XAG"}[symbol]
    inst=base+"-USDT-SWAP"
    response=read(OKX,{"instId":inst,"bar":"4H","limit":260})
    if response.get("code")!="0":raise ValueError("OKX instrument unavailable")
    now_ms=int(now.timestamp()*1000)
    raw=[[ *r[:5],r[7]] for r in response.get("data",[]) if len(r)>=9 and str(r[8])=="1"]
    bars=candles(raw,now_ms)
    if len(bars)<220 or not 0<=now_ms-(bars[-1][0]+MS)<=MS+300000:raise ValueError("missing or stale metal candles")
    x=indicators(bars)
    setup=make_setup(base,"OKX_SWAP",bars,now_ms)
    latest=bars[-1][0]+MS
    points={b[0]+MS:b[4] for b in bars}
    changes=[]
    for h in (1,4,12,24,168):
        target=latest-h*3600000
        if target not in points:
            changes.append({"hours":h,"status":"insufficient_history"});continue
        pct=round((x["price"]/points[target]-1)*100,3)
        changes.append({"hours":h,"status":"observed","change_pct":pct,"direction":"up" if pct>.15 else "down" if pct<-.15 else "flat","reference_at":iso(dt.datetime.fromtimestamp(target/1000,UTC))})
    decision="WAIT";levels={}
    if setup:
        e,sl,t1,t2=(setup[k] for k in ("entry","sl","tp1","tp2"))
        side=setup["side"];rr=abs(t2-e)/abs(e-sl) if e!=sl else 0
        if min(e,sl,t1,t2)>0 and rr>=2 and (sl<e<t1<t2 if side=="LONG" else t2<t1<e<sl if side=="SHORT" else False):
            decision=side;levels={"entry":e,"sl":sl,"tp1":t1,"tp2":t2,"rr":rr}
    return {"symbol":symbol,"instrument":inst,"source":"OKX perpetual","proxy":True,"latest_price":x["price"],"unit":"USDT/troy oz (perpetual; NOT spot)","latest_at":iso(dt.datetime.fromtimestamp(latest/1000,UTC)),"sample_count":len(bars),"coverage_hours":round((latest-bars[0][0]-MS)/3600000,1),"changes":changes,"stale":False,"mtf":None,"status":"OK","ema200":x["ema200"],"atr14":x["atr14"],"bias":"BULLISH" if x["price"]>x["ema200"] else "BEARISH" if x["price"]<x["ema200"] else "NEUTRAL","decision":decision,"paper_only":True,**levels}

US_GROUPS={"indices":["TVC:SPX","NASDAQ:NDX","TVC:DJI","TVC:VIX","TVC:DXY"],"mega_cap":["NASDAQ:AAPL","NASDAQ:MSFT","NASDAQ:NVDA","NASDAQ:AMZN","NASDAQ:GOOGL","NASDAQ:META","NASDAQ:TSLA","NASDAQ:AVGO","NASDAQ:AMD","NYSE:BRK.B","NYSE:JPM","NYSE:V","NYSE:UNH"],"etfs":["AMEX:SPY","NASDAQ:QQQ","AMEX:DIA","AMEX:IWM","AMEX:GLD","AMEX:SLV","NASDAQ:TLT","AMEX:XLF","AMEX:XLK","AMEX:XLE","AMEX:XLV"],"futures":["CME_MINI:ES1!","CME_MINI:NQ1!","CBOT_MINI:YM1!"]}

def us_catalog():
    return {"market":"US","source":"TradingView external chart catalog","groups":US_GROUPS,"symbols":[s for group in US_GROUPS.values() for s in group],"mode":"external_chart","quotes_status":"NOT_INCLUDED"}

NEWS_FEEDS={"Cointelegraph":"https://cointelegraph.com/rss","CoinDesk":"https://www.coindesk.com/arc/outboundfeeds/rss/?outputType=xml","Decrypt":"https://decrypt.co/feed"}
US_QUOTES={"TVC:SPX":"^GSPC","NASDAQ:NDX":"^NDX","TVC:DJI":"^DJI","TVC:VIX":"^VIX","TVC:DXY":"DX-Y.NYB"}
def us_snapshot(now,read=get):
    out=us_catalog()
    def one(pair):
        symbol,ticker=pair
        for host in ("query1.finance.yahoo.com","query2.finance.yahoo.com"):
            try:
                payload=read("https://"+host+"/v8/finance/chart/"+urllib.parse.quote(ticker,safe=""),{"interval":"1h","range":"5d"},{"User-Agent":"Mozilla/5.0 ATLAS-JEV"})
                r=payload["chart"]["result"][0]
                if r.get("meta",{}).get("symbol")!=ticker:raise ValueError("instrument mismatch")
                points=[]
                for t,p in zip(r.get("timestamp",[]),r["indicators"]["quote"][0]["close"]):
                    t=num(t);p=num(p)
                    if t is not None and p is not None and p>0 and t+3600<=now.timestamp():points.append((t+3600,p))
                if not points:raise ValueError("no closed observation")
                t,p=max(points)
                return {"symbol":symbol,"instrument":ticker,"price":p,"unit":"index points","source":"Yahoo Finance","captured_at":iso(dt.datetime.fromtimestamp(t,UTC)),"status":"STALE" if now.timestamp()-t>72*3600 else "OK","timestamp_type":"hourly observation end; not live"}
            except Exception:continue
        return {"symbol":symbol,"instrument":ticker,"status":"UNAVAILABLE","source":"Yahoo Finance"}
    with ThreadPoolExecutor(max_workers=3) as pool:out["quotes"]=list(pool.map(one,US_QUOTES.items()))
    n=sum(x["status"]=="OK" for x in out["quotes"])
    out["quotes_status"]="OK" if n==len(US_QUOTES) else "PARTIAL" if n else "UNAVAILABLE"
    return out

def rss(url):
    req=urllib.request.Request(url,headers={"User-Agent":"ATLAS-NewsReader/3.0","Accept":"application/rss+xml, application/xml, text/xml"})
    with urllib.request.urlopen(req,timeout=8) as response:data=response.read(1_000_001)
    if len(data)>1_000_000:raise ValueError("oversized feed")
    return ET.fromstring(data)
def news_snapshot(now,read_rss=rss):
    items=[];good=[];failed=[];seen=set()
    for source,url in NEWS_FEEDS.items():
        try:
            root=read_rss(url)
            for item in root.findall(".//item")[:40]:
                title=(item.findtext("title") or "").strip()[:300]
                link=(item.findtext("link") or "").strip()
                try:
                    parsed=urllib.parse.urlsplit(link)
                    stamp=email.utils.parsedate_to_datetime(item.findtext("pubDate") or "")
                    age=(now-stamp).total_seconds()
                except Exception:continue
                if not title or parsed.scheme!="https" or not parsed.hostname or parsed.username or link in seen or not -300<=age<=172800:continue
                seen.add(link);items.append({"title":title,"link":link,"source":source,"published":iso(stamp.astimezone(UTC))})
            good.append(source)
        except Exception:failed.append(source)
    return {"items":sorted(items,key=lambda r:r["published"],reverse=True)[:60],"sources_ok":good,"sources_failed":failed,"degraded":not bool(good),"fetched_at":iso(now)}

def liquidity_snapshot(now,read=get):
    try:
        # Fixed public branch: no credentials, no account records.
        repository=os.getenv("GITHUB_REPOSITORY") or os.getenv("ATLAS_REPOSITORY") or "farham2021/atlas-terminal"
        if not re.fullmatch(r"[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+",repository):raise ValueError("invalid repository")
        rows=read("https://raw.githubusercontent.com/"+repository+"/atlas-market-feed/latest.json",{})
        if not isinstance(rows,list):raise ValueError("invalid feed")
        out=[]
        receipts={}
        try:
            raw_receipts=read("https://raw.githubusercontent.com/"+repository+"/atlas-market-feed/public-receipts.json",{})
            if isinstance(raw_receipts,dict):receipts=raw_receipts
        except Exception:pass
        for r in rows[:200]:
            if not isinstance(r,dict) or r.get("timeframe") not in ("1h","4h") or not re.fullmatch(r"[A-Z0-9._-]{1,24}",str(r.get("symbol",""))):continue
            stamp=dt.datetime.fromisoformat(str(r.get("candle_close","")).replace("Z","+00:00"))
            if not -300<=(now-stamp).total_seconds()<=86400:continue
            d=r.get("details") or {};v=d.get("vwap") or {}
            key="|".join(str(r.get(k,"")) for k in ("venue","symbol","timeframe","candle_close"))
            receipt=receipts.get(key,{})
            accepted=None
            try:
                at=dt.datetime.fromisoformat(receipt["acknowledged_at"].replace("Z","+00:00"))
                if receipt.get("status")=="API_ACKNOWLEDGED" and 0<=(now-at).total_seconds()<=86400 and stamp<=at and re.fullmatch(r"[0-9]{1,24}",str(receipt["run_id"])):accepted={"status":"API_ACKNOWLEDGED","acknowledged_at":receipt["acknowledged_at"],"run_id":receipt["run_id"]}
            except (TypeError,KeyError,ValueError,AttributeError):pass
            out.append({**{k:r.get(k) for k in ("symbol","venue","timeframe","candle_close","direction","status","quant_score","alert")},"delivery":accepted or {"status":"UNVERIFIED"},"details":{**{k:d.get(k) for k in ("event","action","trigger_level","invalidation","urgency")},"vwap":{"value":num(v.get("value"))}}})
        return {"status":"OK" if out else "EMPTY","items":out,"source":"ATLAS public market feed"}
    except Exception:return {"status":"UNAVAILABLE","items":[],"source":"ATLAS public market feed"}

def metal_snapshot(now,read=get):
    rows={}
    for symbol in METAL_FUTURES:
        try:
            rows[symbol]=okx_metal(symbol,now,read) if symbol in ("XAUUSD","XAGUSD") else metal_history(symbol,now,read)
        except Exception:
            try:rows[symbol]=metal_history(symbol,now,read)
            except Exception as exc:rows[symbol]={"symbol":symbol,"status":"UNAVAILABLE","error":type(exc).__name__}
    return rows

def brs_exact_quotes(raw,now):
    """Known provider symbols only; exact currency units and vendor time."""
    mapping={"currency":{"USD":"USD_BRS_QUOTE","EUR":"EUR_IRR","AED":"AED_IRR","TRY":"TRY_IRR","THB":"THB_IRR","USDT_IRT":"USDT_IRR"},"gold":{"IR_GOLD_18K":"GOLD18","IR_COIN_EMAMI":"COIN_EMAMI","IR_COIN_BAHAR":"COIN_AZADI","IR_COIN_HALF":"COIN_HALF","IR_COIN_QUARTER":"COIN_QUARTER","IR_COIN_1G":"COIN_GERAMI"}}
    out=[];rejected={}
    for section,aliases in mapping.items():
        rows=raw.get(section) if isinstance(raw.get(section),list) else []
        for native,symbol in aliases.items():
            found=[r for r in rows if isinstance(r,dict) and str(r.get("symbol","")).strip().upper()==native]
            if len(found)!=1:
                rejected[native]="MISSING_OR_AMBIGUOUS";continue
            r=found[0];p=num(r.get("price"));unit=str(r.get("unit","")).strip().lower();ts=num(r.get("time_unix"))
            if p is None or p<=0:rejected[native]="NONPOSITIVE_OR_INVALID_PRICE";continue
            if unit not in ("تومان","irt","toman","tomans","ریال","irr","rial","rials"):rejected[native]="UNKNOWN_UNIT";continue
            if ts is None:rejected[native]="NO_VENDOR_TIMESTAMP";continue
            if ts>1e12:ts/=1000
            if not -300<=(now.timestamp()-ts)<=86400:rejected[native]="STALE_VENDOR_TIMESTAMP";continue
            irr=p if unit in ("ریال","irr","rial","rials") else 10*p
            if native=="USD":
                label=" ".join(str(r.get(k,"")) for k in ("name","name_en","market_type","description")).lower()
                if ("آزاد" in label or "free" in label) and not any(x in label for x in ("official","bank","remittance","دولتی","حواله","مبادله")):symbol="USD_IRR"
            out.append({"symbol":symbol,"price":irr,"captured_at":iso(dt.datetime.fromtimestamp(ts,UTC)),"payload":{"unit_canonical":"IRR","provider":"BRSAPI","source_symbol":native,"method":"provider quote; cash/free-market classification unverified" if native=="USD" else "exact BRSAPI market symbol","timestamp_type":"provider time_unix","pct":num(r.get("change_percent"))}})
    return out,rejected

# Public equity market feed: exact symbol identities; no inferred instrument codes.
IRAN_STOCKS=("فولاد","فملی","شپنا","وبملت","خودرو","خساپا","شستا","وتجارت","وبصادر","فارس")
IRAN_GOLD_FUNDS=("عیار","طلا","کهربا","زر","مثقال","گنج","گوهر","زرفام","تابش","جواهر","ناب")
IRAN_LEVERAGED_FUNDS=("اهرم","شتاب","موج","بیدار","جهش","توان")
IRAN_FIXED_FUNDS=("کمند","اعتماد","کارا","یاقوت","افران","امین یکم","درین","کیان")
IRAN_INDEX_FUNDS=("فیروزه","هم وزن","آرام","کاردان","وبازار","همسنگ")
IRAN_SECTOR_FUNDS=("دارا یکم","پالایش")
IRAN_EQUITY_FUNDS=("آگاس","آساس","کاریس")
FUND_GROUPS={"FUND_GOLD":IRAN_GOLD_FUNDS,"FUND_LEVERAGED":IRAN_LEVERAGED_FUNDS,"FUND_FIXED":IRAN_FIXED_FUNDS,"FUND_INDEX":IRAN_INDEX_FUNDS,"FUND_SECTOR":IRAN_SECTOR_FUNDS,"FUND_EQUITY":IRAN_EQUITY_FUNDS}
FUND_LABELS={"FUND_GOLD":"طلا","FUND_LEVERAGED":"اهرمی","FUND_FIXED":"درآمد ثابت","FUND_INDEX":"شاخصی","FUND_SECTOR":"بخشی / دولتی","FUND_EQUITY":"سهامی","ETF_UNCLASSIFIED":"سایر / نامشخص"}
# Lotus gold fund trades under طلا, not necessarily under لوتوس.
IRAN_TARGETS=IRAN_STOCKS+tuple(s for group in FUND_GROUPS.values() for s in group)
TSE_CDN="https://cdn.tsetmc.com/api/"
def tse_norm(v):
    import unicodedata
    return " ".join(unicodedata.normalize("NFKC",str(v or "")).replace("ي","ی").replace("ك","ک").replace("\u200c"," ").strip().split())

def tse_pick(x,*names):
    for k in names:
        if x.get(k) is not None and x.get(k)!="":return x[k]
    return None

def tse_positive(x,*names):
    for k in names:
        v=num(x.get(k))
        if v is not None and v>0:return v
    return None

def tse_exchange_time(x,now):
    from zoneinfo import ZoneInfo
    try:
        d=str(int(tse_pick(x,"dEven","deven")));h=int(tse_pick(x,"hEven","heven"))
        stamp=dt.datetime.strptime(d+str(h).zfill(6),"%Y%m%d%H%M%S").replace(tzinfo=ZoneInfo("Asia/Tehran")).astimezone(UTC)
        if not -300<=(now-stamp).total_seconds()<=366*86400:return None
        return iso(stamp)
    except (ValueError,TypeError,OverflowError):return None

def tse_fund_type(sym,label):
    sym=tse_norm(sym);label=tse_norm(label)
    for category,symbols in FUND_GROUPS.items():
        if sym in symbols:return category
    if "صندوق" not in label and "سرمایه گذاری قابل معامله" not in label:return None
    if "اهرم" in label:return "FUND_LEVERAGED"
    if any(s in label for s in ("طلا","سکه","شمش")):return "FUND_GOLD"
    if any(s in label for s in ("درآمد ثابت","درامد ثابت","اوراق با درآمد")):return "FUND_FIXED"
    if "شاخص" in label:return "FUND_INDEX"
    if "بخشی" in label:return "FUND_SECTOR"
    if any(s in label for s in ("سهامی","سهام")):return "FUND_EQUITY"
    return "ETF_UNCLASSIFIED"

def tse_quote(x,now,identity=None):
    if not isinstance(x,dict):return None
    ident=identity or x.get("instrument") or x
    if not isinstance(ident,dict):return None
    sym=tse_norm(tse_pick(ident,"lVal18AFC","lva","l18","symbol"))
    name=tse_norm(tse_pick(ident,"lVal30","lvc","l30","name"))
    code=str(tse_pick(ident,"insCode","ins_code") or tse_pick(x,"insCode","ins_code") or "")
    raw_code=tse_pick(x,"insCode","ins_code")
    if raw_code is not None and str(raw_code)!=code:return None
    if not sym or not re.fullmatch(r"[0-9]{10,20}",code):return None
    last=tse_positive(x,"pDrCotVal","pdv","pl");close=tse_positive(x,"pClosing","pcl","pc");p=last or close
    if p is None:return None
    y=tse_positive(x,"priceYesterday","pYesterday","py")
    stamp=tse_exchange_time(x,now)
    age=(now-dt.datetime.fromisoformat(stamp)).total_seconds() if stamp else None
    quote_status="TIME_UNVERIFIED" if age is None else "LAST_SESSION" if age<=7*86400 else "STALE"
    fund=tse_fund_type(sym,name)
    row={"symbol":sym,"name":name or sym,"ins_code":code,"price":p,"unit":"IRR","price_toman":p/10,"price_kind":"LAST_TRADE" if last else "CLOSING","closing_price":close,"pct":round((p/y-1)*100,4) if y else None,"volume":num(tse_pick(x,"qTotTran5J","qtj","tvol")),"trade_value":num(tse_pick(x,"qTotCap","qtc","tval")),"captured_at":stamp or iso(now),"retrieved_at":iso(now),"quote_at":stamp,"timestamp_type":"exchange dEven/hEven (Asia/Tehran)" if stamp else "retrieved_at; exchange trade time unverified","quote_status":quote_status,"source":"TSETMC","is_fund":bool(fund)}
    if fund:row.update(fund_type=fund,category=FUND_LABELS[fund],nav=None,nav_toman=None,bubble_pct=None,nav_status="NOT_QUERIED")
    return row

def apply_redemption_nav(row,payload,now):
    """IRR per unit, explicit redemption price and dated observation only."""
    from zoneinfo import ZoneInfo
    tz=ZoneInfo("Asia/Tehran")
    etf=payload.get("etf") if isinstance(payload,dict) else None
    if isinstance(etf,list):etf=etf[0] if len(etf)==1 else None
    if not isinstance(etf,dict):return "NO_ETF_RECORD"
    code=str(row.get("ins_code") or "")
    returned=str(etf.get("insCode") or "")
    if returned and returned!=code:return "IDENTITY_MISMATCH"
    value=num(etf.get("pRedTran"))
    if value is None or not 0<value<1e15:return "NO_REDEMPTION_NAV"
    try:
        date=dt.datetime.strptime(str(tse_pick(etf,"deven","dEven")),"%Y%m%d").date()
        age=(now.astimezone(tz).date()-date).days
        if age<0 or age>7:return "NAV_DATE_OUT_OF_RANGE"
    except (ValueError,TypeError):return "NAV_DATE_INVALID"
    stamp=tse_exchange_time(etf,now)
    row.update(nav=value,nav_toman=value/10,nav_unit="IRR",nav_type="REDEMPTION",nav_source="TSETMC_ETF",nav_date=date.isoformat(),nav_at=stamp,nav_identity="RESPONSE_MATCHED" if returned else "REQUEST_BOUND")
    # Same exchange day and timestamp proximity required for premium. NAV alone
    # remains useful if board timestamp is not verifiable.
    try:
        quote=dt.datetime.fromisoformat(row["quote_at"])
        if row.get("quote_status")!="LAST_SESSION" or quote.astimezone(tz).date()!=date or not 0<=age<=3:return "NAV_ONLY_QUOTE_TIME_MISMATCH"
        if stamp and abs((quote-dt.datetime.fromisoformat(stamp)).total_seconds())>86400:return "NAV_ONLY_QUOTE_TIME_MISMATCH"
        p=num(row.get("price"))
        if p is None or p<=0:return "NAV_ONLY_NO_MARKET_PRICE"
        row["bubble_pct"]=round(100*(p/value-1),4)
        row["bubble_basis"]="same exchange date; not necessarily simultaneous; excludes fees"
        return "AVAILABLE"
    except (TypeError,ValueError,KeyError):return "NAV_ONLY_QUOTE_TIME_UNVERIFIED"

def enrich_fund_nav(funds,now,read):
    """Bounded public requests; prioritize all target funds, rotate other funds."""
    candidates=[]
    for row in funds:
        row["nav_status"]="PENDING_ROTATION"
        if not re.fullmatch(r"[0-9]{8,20}",str(row.get("ins_code") or "")):
            row["nav_status"]="NO_INSCODE";continue
        candidates.append(row)
    priority=[r for r in candidates if r["symbol"] in IRAN_TARGETS]
    other=[r for r in candidates if r["symbol"] not in IRAN_TARGETS]
    cap=max(1,min(60,int(os.getenv("ATLAS_TSETMC_NAV_MAX_SYMBOLS","50")))) if os.getenv("ATLAS_TSETMC_NAV_MAX_SYMBOLS","50").isdigit() else 50
    offset=(int(now.timestamp()//3600)*max(1,cap-len(priority)))%len(other) if other else 0
    selected=(priority+other[offset:]+other[:offset])[:cap]
    def one(row):
        try:
            payload=read("Fund/GetETFByInsCode/"+row["ins_code"])
            row["nav_status"]=apply_redemption_nav(row,payload,now)
        except Exception as exc:row["nav_status"]="FETCH_ERROR_"+type(exc).__name__
        return row["nav_status"]
    # Probe transport once. If blocked, avoid issuing dozens of failing requests.
    if selected:
        first=one(selected[0])
        if first.startswith("FETCH_ERROR"):
            for r in selected[1:]:r["nav_status"]="PROVIDER_UNAVAILABLE_AFTER_PROBE"
        else:
            with ThreadPoolExecutor(max_workers=3) as pool:list(pool.map(one,selected[1:]))
    return {"selected":len(selected),"nav_available":sum(r.get("nav") is not None for r in funds),"premium_available":sum(r.get("bubble_pct") is not None for r in funds),"categories":{k:sum(r.get("fund_type")==k for r in funds) for k in FUND_LABELS}}

def fetch_iran_bourse_symbols(now,provider):
    """Bulk TSETMC first, then exact search/quote for missing target symbols.
    Existing authenticated BRSAPI collector is fallback per symbol, not all-or-nothing.
    """
    from concurrent.futures import ThreadPoolExecutor
    errors={}; rows={}; duplicates=set()
    def read(path,params=None):
        url=TSE_CDN+path+("?" + urllib.parse.urlencode(params) if params else "")
        return provider.http_json(url,timeout=10,retries=1)
    def add(r):
        if not r:return
        s=r["symbol"]
        if s in duplicates:return
        old=rows.get(s)
        if old and old.get("ins_code") and r.get("ins_code") and old["ins_code"]!=r["ins_code"]:
            duplicates.add(s);rows.pop(s,None);return
        if not old or (r.get("quote_at") and (not old.get("quote_at") or r["quote_at"]>old["quote_at"])):rows[s]=r
    params={"market":0,"showTraded":"false","withBestLimits":"false","hEven":0,"RefID":0}
    params.update({f"paperTypes[{i}]":i+1 for i in range(9)})
    try:
        raw=read("ClosingPrice/GetMarketWatch",params)
        records=raw.get("marketwatch",[]) if isinstance(raw,dict) else []
        if not isinstance(records,list):raise ValueError("marketwatch schema")
        for r in records:add(tse_quote(r,now))
        if not rows:errors["TSETMC_MARKETWATCH"]="NO_VALID_ROWS"
    except Exception as exc:errors["TSETMC_MARKETWATCH"]=type(exc).__name__
    def one(sym):
        try:
            raw=read("Instrument/GetInstrumentSearch/"+urllib.parse.quote(sym,safe=""))
            found=raw.get("instrumentSearch",[]) if isinstance(raw,dict) else []
            exact=[r for r in found if isinstance(r,dict) and tse_norm(r.get("lVal18AFC"))==sym and re.fullmatch(r"[0-9]{10,20}",str(r.get("insCode","")))]
            # Multiple exact instruments: accept unique latest identity date only.
            if not exact:return sym,None,"SYMBOL_NOT_FOUND"
            recent=max(num(r.get("lastDate")) or 0 for r in exact)
            exact=[r for r in exact if (num(r.get("lastDate")) or 0)==recent]
            if len({str(r["insCode"]) for r in exact})!=1:return sym,None,"AMBIGUOUS_IDENTITY"
            identity=exact[0];code=str(identity["insCode"])
            q=read("ClosingPrice/GetClosingPriceInfo/"+code)
            r=tse_quote(q.get("closingPriceInfo"),now,identity) if isinstance(q,dict) else None
            return sym,r,None if r else "NO_VALID_QUOTE"
        except Exception as exc:return sym,None,type(exc).__name__
    missing=[s for s in IRAN_TARGETS if s not in rows or rows[s]["quote_status"] in ("STALE","TIME_UNVERIFIED")]
    # If bulk unavailable, probe once before launching the rest; avoids many calls on blocked network.
    if not rows and missing:
        s,r,error=one(missing[0]);add(r)
        if error:errors["TSETMC_TARGET_PROBE"]=error
        missing=missing[1:] if r else []
    if missing:
        with ThreadPoolExecutor(max_workers=3) as pool:
            for s,r,error in pool.map(one,missing):
                add(r)
                if error:errors["TSETMC:"+s]=error
    # Keep all priority instruments and funds before applying cap to general board.
    # BRS uses existing server-only credentials and provider contract; no key in JEV.
    needs_brs=len(rows)<250 or any(s not in rows or rows[s]["quote_status"]=="STALE" for s in IRAN_TARGETS)
    if provider.BRS and needs_brs:
        try:
            fallback=provider.brs_tse_rows(limit=None) or []
            for r in fallback:
                s=tse_norm(r.get("symbol"));p=num(r.get("price"));meta=r.get("payload") or {}
                if not s or s=="TSE_MARKET" or p is None or p<=0 or s in rows or s in duplicates:continue
                label=tse_norm(meta.get("name")) or s;fund=tse_fund_type(s,label)
                if not fund and meta.get("is_fund_hint"):fund="ETF_UNCLASSIFIED"
                out={"symbol":s,"name":label,"price":p,"price_toman":p/10,"unit":"IRR","price_kind":"LAST_OR_CLOSING","ins_code":str(meta.get("ins_code") or ""),"closing_price":num(meta.get("close")),"pct":num(meta.get("pct")),"volume":num(meta.get("volume")),"trade_value":num(r.get("value")),"real_buyer_power":num(meta.get("real_buyer_power")),"source":"BRSAPI_TSETMC","captured_at":iso(now),"retrieved_at":iso(now),"quote_at":None,"quote_status":"TIME_UNVERIFIED","timestamp_type":"retrieved_at; exchange trade time unverified","is_fund":bool(fund)}
                if fund:out.update(fund_type=fund,category=FUND_LABELS[fund],nav=None,nav_toman=None,bubble_pct=None,nav_status="NOT_QUERIED")
                rows[s]=out
            if not fallback:errors["BRSAPI_TSETMC"]="NO_VALID_ROWS"
        except Exception as exc:errors["BRSAPI_TSETMC"]=type(exc).__name__
    elif needs_brs:errors["BRSAPI_TSETMC"]="KEY_NOT_CONFIGURED"
    if duplicates:errors["TSETMC_DUPLICATE_IDENTITIES"]=sorted(duplicates)
    priority=[rows[s] for s in IRAN_TARGETS if s in rows]
    rest=sorted((r for s,r in rows.items() if s not in IRAN_TARGETS),key=lambda r:(not r["is_fund"],-(r.get("trade_value") or 0),r["symbol"]))
    items=(priority+rest)[:350]
    funds=[r for r in items if r["is_fund"]]
    nav_coverage=enrich_fund_nav(funds,now,read)
    available={r["symbol"] for r in items}
    counts={source:sum(r["source"]==source for r in items) for source in ("TSETMC","BRSAPI_TSETMC")}
    coverage={"requested":list(IRAN_TARGETS),"missing":[s for s in IRAN_TARGETS if s not in available],"source_counts":counts,"stocks":len(items)-len(funds),"funds":len(funds),"time_unverified":sum(r["quote_status"]=="TIME_UNVERIFIED" for r in items),"stale":sum(r["quote_status"]=="STALE" for r in items),"nav":nav_coverage,"note":"طلا = صندوق طلای لوتوس؛ redemption NAV only; same exchange date for premium; quote timestamps may be unverified."}
    return items,funds,errors,coverage

def iran_bourse_self_test():
    from types import SimpleNamespace
    now=dt.datetime(2026,12,3,10,tzinfo=UTC)
    a={"lva":"فولاد","lvc":"فولاد مباركه","insCode":"12345678901234567","pdv":2500,"pcl":2400,"py":2000,"qtj":10,"qtc":25000,"dEven":20261203,"hEven":123000}
    r=tse_quote(a,now)
    assert r["price_toman"]==250 and r["pct"]==25 and r["quote_at"]=="2026-12-03T09:00:00+00:00"
    assert tse_quote({**a,"pdv":0,"pcl":2000},now)["price_kind"]=="CLOSING"
    assert tse_quote({**a,"dEven":None},now)["quote_status"]=="TIME_UNVERIFIED"
    assert tse_quote({**a,"insCode":"123"},now) is None
    def read(url,**kw):
        if "GetMarketWatch" in url:return {"marketwatch":[a]}
        return {"instrumentSearch":[]}
    b={"symbol":"عيار","price":15000,"payload":{"name":"صندوق طلا","pct":1}}
    p=SimpleNamespace(BRS="fixture",http_json=read,brs_tse_rows=lambda **kw:[b])
    items,funds,errors,coverage=fetch_iran_bourse_symbols(now,p)
    assert len(items)==2 and funds[0]["symbol"]=="عیار" and funds[0]["source"]=="BRSAPI_TSETMC"
    assert coverage["source_counts"]=={"TSETMC":1,"BRSAPI_TSETMC":1}
    assert "فملی" in coverage["missing"] and funds[0]["nav"] is None
    assert tse_fund_type("آگاس","")== "FUND_EQUITY" and tse_fund_type("فیروزه","")=="FUND_INDEX" and tse_fund_type("اهرم","")=="FUND_LEVERAGED"
    nav_row={**r,"price":9500,"nav":None,"bubble_pct":None}
    fixture={"etf":{"insCode":r["ins_code"],"pRedTran":10000,"deven":20261203}}
    assert apply_redemption_nav(nav_row,fixture,now)=="AVAILABLE" and nav_row["bubble_pct"]==-5 and nav_row["nav_toman"]==1000
    mismatch={**r,"nav":None,"bubble_pct":None}
    assert apply_redemption_nav(mismatch,{"etf":{**fixture["etf"],"insCode":"999999999999"}},now)=="IDENTITY_MISMATCH" and mismatch["nav"] is None
    untimed={**r,"quote_at":None,"nav":None,"bubble_pct":None}
    assert apply_redemption_nav(untimed,fixture,now)=="NAV_ONLY_QUOTE_TIME_UNVERIFIED" and untimed["bubble_pct"] is None
    assert apply_redemption_nav({**r},{"etf":{"pRedTran":10000,"deven":20261101}},now)=="NAV_DATE_OUT_OF_RANGE"

def iran_snapshot(now, provider=None):
    """Reuse public collectors only. No DB reads/writes; no raw vendor records or keys."""
    public_build=provider is None
    if provider is None:
        import iran_data_collector_v2 as provider
    rows=[]; fx=[]; funds=[]; errors={}; source=None; bourse_coverage=None
    if public_build:
        rows,funds,errors,bourse_coverage=fetch_iran_bourse_symbols(now,provider)
        source="+".join(s for s,n in bourse_coverage["source_counts"].items() if n) or None
    for name,fetch in (() if public_build else (("BRSAPI",provider.brs_tse_rows),("TSETMC",provider.tsetmc))):
        try:
            if name=="BRSAPI" and not provider.BRS:continue
            raw=fetch() or []
            seen=set()
            for r in raw:
                symbol=str(r.get("symbol") or "").strip()
                price=num(r.get("price")); p=r.get("payload") or {}
                if not symbol or symbol=="TSE_MARKET" or symbol in seen or price is None or price<=0:continue
                seen.add(symbol)
                label=str(p.get("name") or symbol)[:140]
                fund=bool(p.get("is_fund_hint")) or any(k in label for k in ("صندوق","سرمایه گذاری قابل معامله","سرمایه‌گذاری قابل معامله"))
                row={"symbol":symbol[:80],"name":label,"price":price,"unit":"IRR","price_toman":price/10,"captured_at":r.get("captured_at"),"source":name,"timestamp_type":"retrieved_at; exchange trade time unverified","pct":num(p.get("pct")),"volume":num(p.get("volume")),"trade_value":num(r.get("value")),"real_buyer_power":num(p.get("real_buyer_power")),"is_fund":fund}
                rows.append(row)
                if fund:funds.append({**row,"fund_type":"ETF (name-based classification)","nav":None,"nav_status":"NOT_QUERIED"})
            if rows:source=name;break
            errors[name]="NO_VALID_ROWS"
        except Exception as exc:errors[name]=type(exc).__name__
    if provider.BRS and not public_build:
        try:
            raw=provider.brs_get("/Market/Gold_Currency.php",retries=1)
            if not isinstance(raw,dict):raise ValueError("invalid FX response")
            candidates,diagnostics=brs_exact_quotes(raw,now)
            if diagnostics:errors["FX_EXACT_REJECTED"]=diagnostics
            if not candidates:errors["FX_SCHEMA_FIELDS"]=";".join(k+":"+",".join(sorted({str(f)[:40] for x in raw.get(k,[])[:5] if isinstance(x,dict) for f in x})) for k in ("currency","gold") if isinstance(raw.get(k),list))[:500]
            seen=set()
            for r in candidates:
                p=r.get("payload") or {}; unit=p.get("unit_canonical"); price=num(r.get("price")); sym=r.get("symbol")
                if not sym or sym in seen or unit not in ("IRR","TOMAN") or price is None or price<=0:continue
                seen.add(sym)
                fx.append({"symbol":sym,"price":price,"price_toman":price/10 if unit=="IRR" else price,"unit":unit,"captured_at":r.get("captured_at"),"source":p.get("provider"),"method":p.get("method"),"timestamp_type":p.get("timestamp_type","retrieved_at; quote time unverified"),"pct":p.get("pct")})
        except Exception as exc:errors["FX"]=type(exc).__name__
    else:errors["FX"]="BRSAPI_FX_PUBLICATION_DISABLED" if public_build else "BRSAPI_KEY_UNAVAILABLE"
    if not fx:errors.setdefault("FX","NO_VALID_UNIT_AND_SYMBOL_ROWS")
    return {"status":"OK" if rows else "UNAVAILABLE","source":source,"items":rows,"funds":funds,"fx":fx,"fx_status":"OK" if fx else "UNAVAILABLE","retrieved_at":iso(now),"errors":errors,"coverage":"up to 350 priority, fund and most active symbols; not entire exchange","bourse_coverage":bourse_coverage}

def build_radar_and_reports(assets, metals, iran, now):
    """Research radar based on observed values, not probabilities or confirmed signals."""
    radar=[]; reports=[]
    def add(symbol,market,price,rsi,atr,pct,at,source,side="WAIT"):
        if price is None or price<=0:return
        rsi=num(rsi); atr=num(atr); pct=num(pct)
        if rsi is not None and 0<=rsi<=100:
            score=min(100,round(abs(rsi-50)*2.2))
            regime="EXTREME_RSI" if rsi>=70 or rsi<=30 else "RSI_DEVIATION"
            direction="OVERBOUGHT" if rsi>=70 else "OVERSOLD" if rsi<=30 else "NEUTRAL"
            method="RSI deviation (heuristic; not volatility)"
        elif pct is not None:
            score=min(100,round(abs(pct)*10))
            regime="OBSERVED_MOVE";direction="UP" if pct>0 else "DOWN" if pct<0 else "FLAT"
            method="Absolute observed percentage change x10 (heuristic)"
        else:return
        level="high" if score>=45 else "moderate" if score>=25 else "low"
        radar.append({"symbol":symbol,"market":market,"risk_score":score,"alert_level":level,"regime":regime,"direction":direction,"signal":side,"rsi":rsi,"atr_pct":round(atr/price*100,3) if atr is not None and atr>=0 else None,"observed_change_pct":pct,"captured_at":at,"source":source,"method":method})
    for a in assets:
        add(a["symbol"],"CRYPTO_PERP",num(a.get("price")),a.get("rsi"),a.get("atr14"),None,a.get("candle_closed_at"),a.get("source"),a.get("side","WAIT"))
        reports.append({"symbol":a["symbol"],"direction":a.get("side","WAIT"),"decision_state":"RESEARCH_ONLY","price":a.get("price"),"rsi":a.get("rsi"),"ema200":a.get("ema200"),"atr14":a.get("atr14"),"captured_at":a.get("candle_closed_at"),"source":a.get("source")})
    for symbol,m in metals.items():
        if m.get("status")!="OK" or m.get("stale"):continue
        pct=next((x.get("change_pct") for x in m.get("changes",[]) if x.get("hours")==4 and x.get("status")=="observed"),None)
        add(symbol,"METALS_PROXY",num(m.get("latest_price")),None,m.get("atr14"),pct,m.get("latest_at"),m.get("source"),m.get("decision","WAIT"))
    for a in iran.get("items",[]):
        add(a["symbol"],"IRAN_EQUITY",num(a.get("price")),None,None,a.get("pct"),a.get("captured_at"),a.get("source"))
    radar.sort(key=lambda r:(-r["risk_score"],r["market"],r["symbol"]))
    # These are generated views, not receipts of old production cycle execution.
    cycles={}
    for cycle in ("HOURLY","DEEP4H","DAILY16","NIGHTLY23"):
        cycles[cycle]={"status":"SNAPSHOT_VIEW" if reports else "NO_DATA","generated_at":iso(now),"last_run_utc":None,"summary":f"{len(reports)} closed 4H perpetual observations; {sum(r['direction'] in ('LONG','SHORT') for r in reports)} research candidates. Not a verified historical cycle or Telegram receipt.","rows":reports if cycle in ("HOURLY","DEEP4H") else reports[:10]}
    return {"risk_radar":radar[:100],"coverage":{"crypto":len(assets),"iran":len(iran.get("items",[])),"metals":sum(m.get("status")=="OK" for m in metals.values())},"cycles":cycles,"status":"OK" if radar else "UNAVAILABLE","method":"Market-specific heuristic; scores are not calibrated and cannot be compared as probabilities."}

def read_oos(path):
    missing={"status":"AWAITING_EVIDENCE","reason":"No compatible completed historical research artifact has been retrieved. No performance claim."}
    if not path:return missing
    try:
        folder=Path(path); summary=json.loads((folder/"summary.json").read_text())
        trades=json.loads((folder/"trades.json").read_text())
        provenance=json.loads((folder/"provenance.json").read_text())
        from atlas_futures_backtest_18m import metrics
        if not isinstance(trades,list) or len(trades)>100000:raise ValueError("trade format")
        expected=research_fingerprint()
        if provenance.get("strategy_sha256")!=expected:raise ValueError("incompatible research code")
        if not re.fullmatch(r"[0-9a-f]{40}",str(provenance.get("commit",""))) or not str(provenance.get("run_id","")).isdigit():raise ValueError("provenance")
        aggregate=metrics(trades);stored=summary["aggregate_oos"]
        if stored.get("trades")!=aggregate.get("trades") or any(num(t.get("net_r")) is None for t in trades):raise ValueError("aggregate mismatch")
        if trades:
            for k in ("win_rate","mean_net_r","max_drawdown_r"):
                if num(stored.get(k))!=num(aggregate.get(k)):raise ValueError("metric mismatch")
        symbols=summary.get("symbols",{})
        complete=summary.get("all_symbols_covered") is True
        empirical=complete and summary.get("all_funding_empirical") is True and all(t.get("funding_mode")=="empirical" for t in trades)
        accepted=empirical and len(trades)>=50 and len(symbols)==3 and set(symbols)=={"BTC","ETH","SOL"} and all(len(v.get("windows",[]))==3 for v in symbols.values()) and summary.get("verdict")=="EMPIRICAL_RESEARCH_COMPLETE"
        return {"status":summary.get("verdict","INCOMPLETE"),"reason":"Historical paper research; not actual fills or production signal hit rate.","start":summary.get("start"),"end":summary.get("end"),"trades":len(trades),"win_rate":num(aggregate.get("win_rate")),"net_r":round(sum(float(t["net_r"]) for t in trades),4) if trades else None,"max_dd_r":num(aggregate.get("max_drawdown_r")),"profit_factor":num(aggregate.get("profit_factor")),"funding_empirical":empirical,"acceptance_evidence":accepted,"symbols":{k:{"verdict":v.get("verdict"),"funding_mode":v.get("funding_mode"),"metrics":v.get("metrics"),"windows":v.get("windows",[])} for k,v in symbols.items()},"provenance":provenance}
    except Exception as exc:return {**missing,"reason":"Historical evidence rejected: "+type(exc).__name__+": "+str(exc)[:120]}

def research_fingerprint():
    h=hashlib.sha256()
    for path in ("atlas_futures_backtest_18m.py","atlas_futures_v2.py","atlas/trading/futures_costs.py"):
        h.update(path.encode());h.update(Path(path).read_bytes())
    return h.hexdigest()


# TGJU fallback: normalized authorized feed, never scrape the public website.
TGJU_SYMBOLS=frozenset(("USD_IRR","EUR_IRR","AED_IRR","GOLD18","MITHQAL","COIN_EMAMI","COIN_AZADI","COIN_HALF","COIN_QUARTER","SILVER999"))
def tgju_normalized_rows(raw,now):
    """Contract for an authorized integration adapter; not the vendor's API schema."""
    if not isinstance(raw,dict) or not isinstance(raw.get("quotes"),list):raise ValueError("TGJU normalized feed contract")
    accepted=[]
    for symbol in sorted(TGJU_SYMBOLS):
        matches=[r for r in raw["quotes"] if isinstance(r,dict) and r.get("symbol")==symbol]
        if len(matches)!=1:continue
        r=matches[0]; p=num(r.get("price")); unit=r.get("unit")
        if p is None or p<=0 or unit not in ("IRR","TOMAN"):continue
        try:
            t=dt.datetime.fromisoformat(r["captured_at"].replace("Z","+00:00"))
            if not -300<=(now-t).total_seconds()<=14400:continue
        except (KeyError,ValueError,TypeError,AttributeError):continue
        toman=p/10 if unit=="IRR" else p
        accepted.append({"symbol":symbol,"price":toman*10,"price_toman":toman,"unit":"IRR","source":"TGJU","captured_at":iso(t.astimezone(UTC)),"timestamp_type":"authorized feed quote time","method":"authorized TGJU normalized market quote"})
    return accepted

def tgju_fallback(iran,now,read=get):
    """Missing/stale symbols only. Public output requires explicit authorization."""
    errors=iran.setdefault("errors",{})
    url=os.getenv("TGJU_AUTHORIZED_FEED_URL","").strip()
    if os.getenv("TGJU_PUBLICATION_AUTHORIZED","").lower()!="true" or not url:
        iran["tgju_status"]="REFERENCE_ONLY"
        return iran
    try:
        u=urllib.parse.urlsplit(url)
        if u.scheme!="https" or not u.hostname or u.username or u.password or u.fragment or u.query:raise ValueError("invalid authorized feed URL")
        rows=iran.setdefault("fx",[])
        def fresh(r):
            try:return not r.get("derived") and num(r.get("price_toman")) is not None and r["price_toman"]>0 and -300<=(now-dt.datetime.fromisoformat(r["captured_at"].replace("Z","+00:00"))).total_seconds()<=14400
            except (TypeError,ValueError,KeyError,AttributeError):return False
        needed=TGJU_SYMBOLS-{r.get("symbol") for r in rows if fresh(r)}
        if not needed:iran["tgju_status"]="NOT_NEEDED";return iran
        new=[r for r in tgju_normalized_rows(read(url,{}),now) if r["symbol"] in needed]
        if new:
            replaced={r["symbol"] for r in new}
            rows[:]=[r for r in rows if r.get("symbol") not in replaced]+new
            iran["fx_status"]="OK"
        iran["tgju_status"]="OK" if {r["symbol"] for r in new}==needed else "PARTIAL" if new else "UNAVAILABLE"
    except Exception as exc:
        iran["tgju_status"]="UNAVAILABLE";errors["TGJU"]=type(exc).__name__
    return iran

def tgju_self_test():
    from unittest.mock import patch
    now=dt.datetime(2026,1,1,tzinfo=UTC)
    fresh={"symbol":"GOLD18","price":75000000,"unit":"IRR","captured_at":iso(now)}
    old={"symbol":"COIN_HALF","price":1,"unit":"TOMAN","captured_at":iso(now-dt.timedelta(hours=5))}
    raw={"quotes":[fresh,old,{"symbol":"USD_IRR","price":100000,"unit":"UNKNOWN","captured_at":iso(now)}]}
    rows=tgju_normalized_rows(raw,now)
    assert len(rows)==1 and rows[0]["price_toman"]==7500000
    assert not tgju_normalized_rows({"quotes":[fresh,fresh]},now)
    with patch.dict(os.environ,{"TGJU_PUBLICATION_AUTHORIZED":"false","TGJU_AUTHORIZED_FEED_URL":"https://example.invalid/feed"}):
        assert tgju_fallback({"fx":[]},now,lambda *a: (_ for _ in ()).throw(AssertionError("unauthorized request")))["tgju_status"]=="REFERENCE_ONLY"
    with patch.dict(os.environ,{"TGJU_PUBLICATION_AUTHORIZED":"true","TGJU_AUTHORIZED_FEED_URL":"https://example.invalid/feed"}):
        state=tgju_fallback({"fx":[]},now,lambda *a:raw)
        assert state["fx"][0]["source"]=="TGJU" and state["tgju_status"]=="PARTIAL"
        state=tgju_fallback({"fx":[{"symbol":"GOLD18","price_toman":7000000,"captured_at":iso(now),"source":"PRIMARY"}]},now,lambda *a:raw)
        assert state["fx"][0]["source"]=="PRIMARY" and len(state["fx"])==1

def iran_fx_fallback(iran,metals,now,read=get,ranking=None):
    """Keep local prices separate from inferred valuation. Never substitute USDT for cash USD."""
    rows=iran["fx"];errors=iran.setdefault("errors",{})
    existing={x.get("symbol") for x in rows}
    if "USDT_IRR" not in existing:
        for source,url in (("NOBITEX","https://apiv2.nobitex.ir/v3/orderbook/USDTIRT"),("WALLEX","https://api.wallex.ir/v1/markets")):
            try:
                d=read(url,{})
                if source=="NOBITEX":
                    if d.get("status")!="ok":raise ValueError("provider")
                    p=num(d.get("lastTradePrice"));stamp=num(d.get("lastUpdate"))
                    if stamp is None or not -60000<=now.timestamp()*1000-stamp<=300000:raise ValueError("stale orderbook")
                    unit="IRR";t=iso(dt.datetime.fromtimestamp(stamp/1000,UTC));kind="orderbook update; last trade time unverified"
                else:
                    if d.get("success") is not True:raise ValueError("provider")
                    x=d["result"]["symbols"]["USDTTMN"]
                    if x.get("symbol")!="USDTTMN":raise ValueError("pair")
                    p=num(x["stats"]["lastPrice"]);unit="TOMAN";t=iso(now);kind="retrieved_at; last trade time unverified"
                toman=p/10 if p is not None and unit=="IRR" else p
                if toman is None or not 1000<toman<10000000:raise ValueError("unit or price")
                rows.append({"symbol":"USDT_IRR","price":toman*10,"price_toman":toman,"unit":"IRR","captured_at":t,"source":source,"method":"USDT local last price","timestamp_type":kind})
                break
            except Exception as exc:errors["FX_"+source]="HTTP_"+str(exc.code) if isinstance(exc,urllib.error.HTTPError) else type(exc).__name__
    usdt=next((x for x in rows if x.get("symbol")=="USDT_IRR"),None)
    gold=metals.get("XAUUSD") or {}
    # Use an explicitly USDT-quoted gold proxy only; no USD/USDT parity assumption.
    if usdt and gold.get("status")=="OK" and gold.get("unit","").startswith("USDT/troy oz") and num(gold.get("latest_price")) and gold["latest_price"]>0:
        value=gold["latest_price"]/31.1034768*.75*usdt["price_toman"]
        rows.append({"symbol":"GOLD18_FAIR","price":value,"price_toman":value,"unit":"TOMAN","captured_at":iso(now),"source":str(gold.get("source"))+" x "+str(usdt.get("source")),"method":"indicative 18K gram: USDT gold perpetual per troy oz × local USDT /31.1034768 × 0.75; not retail quote","timestamp_type":"calculated from separate observations","derived":True,"inputs_at":[gold.get("latest_at"),usdt.get("captured_at")]})
    # Explicit reference calculations, not observed local cash quotes.
    symbols={x["symbol"] for x in rows}
    if usdt and "USD_IRR" not in symbols:
        tether=next((x for x in (ranking or {}).get("items",[]) if x.get("id")=="tether"),None)
        peg=num((tether or {}).get("price_usd"))
        if peg is not None and .8<=peg<=1.2:
            rows.append({"symbol":"USD_PROXY","price":usdt["price_toman"]/peg,"price_toman":usdt["price_toman"]/peg,"unit":"TOMAN","derived":True,"source":str(usdt["source"])+" x CoinGecko USDT/USD","captured_at":iso(now),"inputs_at":[usdt.get("captured_at"),tether.get("price_at")],"method":"USDT local / USDTUSD; indicative, not cash dollar"})
    base=next((x for x in rows if x["symbol"]=="USD_IRR"),None) or next((x for x in rows if x["symbol"]=="USD_BRS_QUOTE"),None) or next((x for x in rows if x["symbol"]=="USD_PROXY"),None)
    if base and not {"EUR_IRR","AED_IRR","TRY_IRR"}<=symbols:
        try:
            rates=read("https://api.frankfurter.dev/v2/rates",{"base":"USD","quotes":"EUR,AED,TRY"})
            for code in ("EUR","AED","TRY"):
                if code+"_IRR" in symbols:continue
                matches=[x for x in rates if isinstance(x,dict) and x.get("base")=="USD" and x.get("quote")==code]
                if len(matches)!=1:continue
                r=matches[0];value=num(r.get("rate"));day=dt.date.fromisoformat(r["date"])
                if value is None or value<=0 or not 0<=(now.date()-day).days<=4:continue
                p=base["price_toman"]/value
                rows.append({"symbol":code+"_PROXY","price":p,"price_toman":p,"unit":"TOMAN","derived":True,"source":str(base.get("source"))+" x Frankfurter","captured_at":iso(now),"inputs_at":[base.get("captured_at"),r["date"]],"method":"USD local reference / USD-to-fiat daily reference; not cash quote"})
        except Exception as exc:errors["FX_REFERENCE"]=type(exc).__name__
    fair=next((x for x in rows if x["symbol"]=="GOLD18_FAIR"),None)
    if fair:
        for code,grams in (("COIN_EMAMI",8.13598),("COIN_AZADI",8.13598),("COIN_HALF",4.0665),("COIN_QUARTER",2.03325)):
            p=fair["price_toman"]*grams*.9/.75
            rows.append({"symbol":code+"_FAIR","price":p,"price_toman":p,"unit":"TOMAN","derived":True,"source":fair["source"],"captured_at":iso(now),"inputs_at":fair.get("inputs_at"),"method":"approximate bullion content; grams="+str(grams)+", fineness 0.900; no retail premium","weight_reference":"https://en.wikipedia.org/wiki/Bahar_Azadi_Coin"})
    symbols={x["symbol"] for x in rows}
    required={"USD_IRR","EUR_IRR","AED_IRR","TRY_IRR","USDT_IRR","GOLD18","COIN_EMAMI","COIN_AZADI","COIN_HALF","COIN_QUARTER"}
    iran["fx_missing_market_quotes"]=sorted(required-symbols)
    iran["fx_status"]="OK" if required<=symbols else "PARTIAL" if rows else "UNAVAILABLE"
    return iran

def timeframe_observation(symbol, bar, now, read=get, source="OKX_SWAP"):
    """Same instrument, UTC closed bars, contiguous 250-bar EMA seed; no cross-timeframe lookahead claims."""
    interval={"1H":3600000,"1Dutc":86400000}[bar]
    asof=int(now.timestamp()*1000)
    missing={"status":"UNAVAILABLE","trend":"UNKNOWN","price":None,"ema200":None,"rsi14":None,"closed_at":None,"bars":0,"source":source,"bar":bar}
    try:
        a=perp_bars(symbol,bar,now,read,source,min_bars=55 if bar=="1Dutc" else 220)
        closes=[r[4] for r in a];period=200 if len(a)>=220 else 50;ema=sum(closes[:period])/period
        for p in closes[period:]:ema+=(p-ema)*2/(period+1)
        delta=[y-x for x,y in zip(closes,closes[1:])]
        gains=[max(0,x) for x in delta];losses=[max(0,-x) for x in delta]
        g=sum(gains[:14])/14;l=sum(losses[:14])/14
        for gain,loss in zip(gains[14:],losses[14:]):g=(13*g+gain)/14;l=(13*l+loss)/14
        rsi=50 if g==l==0 else 100 if l==0 else 100-100/(1+g/l)
        p=closes[-1]
        if not all(math.isfinite(x) for x in (p,ema,rsi)):raise ValueError("nonfinite")
        return {"status":"OK" if period==200 else "SHORT_HISTORY","trend":"BULLISH" if p>ema else "BEARISH" if p<ema else "NEUTRAL","price":p,"ema200":ema if period==200 else None,"ema_period":period,"ema_reference":ema,"change_pct":100*(p/closes[-2]-1),"rsi14":rsi,"closed_at":iso(dt.datetime.fromtimestamp((a[-1][0]+interval)/1000,UTC)),"bars":len(a),"source":source,"bar":bar}
    except Exception as exc:return {**missing,"reason":type(exc).__name__}

def add_market_context(row,daily,hourly,deriv):
    """Enrich only, without promoting or altering the canonical 4H strategy."""
    side=row["side"];d1=daily["trend"];h4="BULLISH" if row["price"]>row["ema200"] else "BEARISH" if row["price"]<row["ema200"] else "NEUTRAL"
    aligned=None if side=="WAIT" or daily["status"]!="OK" else ((side=="LONG" and d1=="BULLISH") or (side=="SHORT" and d1=="BEARISH"))
    row.update(d1_trend=d1,h4_trend=h4,h1_trend=hourly["trend"],mtf_aligned=aligned,
               timeframes={"1d":daily,"1h":hourly,"4h":{"status":"OK","trend":h4,"closed_at":row["candle_closed_at"],"price":row["price"],"ema200":row["ema200"],"ema_period":200,"change_pct":row.get("change_4h_pct"),"rsi14":row["rsi"],"source":row["source"]}},
               fr_pct=deriv.get("funding_rate_pct"),oi_usd=deriv.get("open_interest_usd"),crowding=deriv.get("crowding","UNKNOWN"),
               derivatives_status=deriv.get("status","UNAVAILABLE"),funding_observed_at=deriv.get("funding_observed_at"),oi_at=deriv.get("oi_at"),
               funding_interval_hours=deriv.get("funding_interval_hours"),derivatives_source=deriv.get("source"),oi_usdt=deriv.get("open_interest_usdt"),oi_fx_at=deriv.get("oi_fx_at"),oi_fx_source=deriv.get("oi_fx_source"))
    return row

def derivatives_snapshot(now,read=get,symbols=WATCHLIST):
    """Public OKX current exchange observations; no historical funding or aggregate claims."""
    base="https://www.okx.com/api/v5/public/"
    symbols=tuple(dict.fromkeys(symbols))
    result={"source":"OKX_SWAP","scope":"EXCHANGE_ONLY","status":"UNAVAILABLE","fetched_at":iso(now),"symbols":{}}
    def fresh_ms(v,age):
        t=num(v)
        return t is not None and -60000<=now.timestamp()*1000-t<=age
    try:
        response=read(base+"open-interest",{"instType":"SWAP"})
        if response.get("code")!="0":raise ValueError("OKX open interest")
        oi={r.get("instId"):r for r in response.get("data",[]) if isinstance(r,dict)}
    except Exception:oi={}
    def one(symbol):
        inst=symbol+"-USDT-SWAP";x=oi.get(inst,{})
        row={"instrument":inst,"source":"OKX_SWAP","open_interest_usd":None,"oi_at":None,"funding_rate_pct":None,"funding_at":None,"funding_observed_at":None,"funding_interval_hours":None,"crowding":"UNKNOWN"}
        v=num(x.get("oiUsd"))
        if v is not None and v>0 and fresh_ms(x.get("ts"),300000):
            row.update(open_interest_usd=v,oi_at=iso(dt.datetime.fromtimestamp(float(x["ts"])/1000,UTC)))
        try:
            d=read(base+"funding-rate",{"instId":inst})
            f=next(r for r in d.get("data",[]) if isinstance(r,dict) and r.get("instId")==inst)
            rate=num(f.get("fundingRate"));at=num(f.get("fundingTime"))
            if d.get("code")=="0" and rate is not None and abs(rate)<=0.1 and at is not None and abs(now.timestamp()*1000-at)<=86400000 and fresh_ms(f.get("ts"),300000):
                next_at=num(f.get("nextFundingTime"))
                interval=(next_at-at)/3600000 if next_at is not None and 0<next_at-at<=24*3600000 else None
                pct=rate*100
                # Fixed per-settlement threshold, not calibrated evidence of actual positioning.
                row.update(funding_rate_pct=pct,funding_at=iso(dt.datetime.fromtimestamp(at/1000,UTC)),funding_observed_at=iso(dt.datetime.fromtimestamp(float(f["ts"])/1000,UTC)),funding_interval_hours=interval,crowding="CROWDED_LONG" if pct>=.03 else "CROWDED_SHORT" if pct<=-.03 else "NEUTRAL")
        except Exception:pass
        row["status"]="OK" if row["open_interest_usd"] is not None and row["funding_rate_pct"] is not None else "PARTIAL" if row["open_interest_usd"] is not None or row["funding_rate_pct"] is not None else "UNAVAILABLE"
        return symbol,row
    with ThreadPoolExecutor(max_workers=4) as pool:result["symbols"]=dict(pool.map(one,symbols))
    good=sum(r["status"]!="UNAVAILABLE" for r in result["symbols"].values())
    result["status"]="OK" if symbols and all(r["status"]=="OK" for r in result["symbols"].values()) else "PARTIAL" if good else "UNAVAILABLE"
    return result

def alternate_derivative(symbol,source,now,read=get):
    inst=perp_instrument(symbol,source)
    row={"instrument":inst,"source":source,"status":"UNAVAILABLE","open_interest_usd":None,"oi_at":None,"funding_rate_pct":None,"funding_at":None,"funding_observed_at":None,"funding_interval_hours":None,"crowding":"UNKNOWN"}
    asof=now.timestamp()*1000
    def fresh(t):
        t=num(t)
        return t is not None and -60000<=asof-t<=300000
    def timestamp(t):return iso(dt.datetime.fromtimestamp(float(t)/1000,UTC))
    try:
        if source=="BYBIT_LINEAR":
            d=read("https://api.bybit.com/v5/market/tickers",{"category":"linear","symbol":inst})
            if d.get("retCode")!=0 or not fresh(d.get("time")):return row
            x=next(x for x in d["result"]["list"] if x.get("symbol")==inst)
            oi=num(x.get("openInterestValue"));rate=num(x.get("fundingRate"));at=num(x.get("nextFundingTime"));observed=d["time"]
            if oi is not None and oi>0:row.update(open_interest_usd=oi,oi_at=timestamp(observed))
        elif source=="BINANCE_FAPI":
            x=read("https://fapi.binance.com/fapi/v1/premiumIndex",{"symbol":inst})
            if x.get("symbol")!=inst or not fresh(x.get("time")):return row
            rate=num(x.get("lastFundingRate"));at=num(x.get("nextFundingTime"));observed=x["time"]
            try:
                oi=read("https://fapi.binance.com/fapi/v1/openInterest",{"symbol":inst})
                amount=num(oi.get("openInterest"));mark=num(x.get("markPrice"))
                if oi.get("symbol")==inst and fresh(oi.get("time")) and abs(float(oi["time"])-float(observed))<=60000 and amount and amount>0 and mark and mark>0:
                    row.update(open_interest_usd=amount*mark,oi_at=timestamp(oi["time"]),oi_method="base quantity x mark price")
            except Exception:pass
        elif source=="GATE_USDT":
            x=read("https://api.gateio.ws/api/v4/futures/usdt/contracts/"+inst,{})
            if x.get("name")!=inst or x.get("type")!="direct" or x.get("in_delisting") is not False:return row
            rate=num(x.get("funding_rate"));at=num(x.get("funding_next_apply"));interval=num(x.get("funding_interval"))
            if rate is None or abs(rate)>.1 or at is None or not -300<=at-now.timestamp()<=86400 or interval is None or not 0<interval<=86400:return row
            pct=rate*100
            row.update(status="PARTIAL",funding_rate_pct=pct,funding_at=iso(dt.datetime.fromtimestamp(at,UTC)),funding_observed_at=iso(now),funding_interval_hours=interval/3600,crowding="CROWDED_LONG" if pct>=.03 else "CROWDED_SHORT" if pct<=-.03 else "NEUTRAL",timestamp_type="retrieved_at; provider quote time unverified")
            size,mult,mark=(num(x.get(k)) for k in ("position_size","quanto_multiplier","mark_price"))
            if size is not None and size>=0 and mult is not None and mult>0 and mark is not None and mark>0:
                value=size*mult*mark
                if math.isfinite(value):row.update(open_interest_usdt=value,oi_at=iso(now),oi_method="long contract count x contract multiplier x mark USDT")
            return row
        else:return row
        if rate is not None and abs(rate)<=.1 and at is not None and abs(asof-at)<=86400000:
            pct=rate*100
            row.update(funding_rate_pct=pct,funding_at=timestamp(at),funding_observed_at=timestamp(observed),crowding="CROWDED_LONG" if pct>=.03 else "CROWDED_SHORT" if pct<=-.03 else "NEUTRAL")
    except Exception:pass
    row["status"]="OK" if row["open_interest_usd"] is not None and row["funding_rate_pct"] is not None else "PARTIAL" if row["open_interest_usd"] is not None or row["funding_rate_pct"] is not None else "UNAVAILABLE"
    return row


# Reference metal content, not retail NAV or a trade recommendation.
IRAN_VALUATION_SPECS=(
 ("GOLD18","GOLD18","طلای ۱۸ عیار / گرم","XAUUSD",.75/31.1034768,2.5),
 ("MITHQAL","MITHQAL","مظنه / مثقال ۷۰۵","XAUUSD",4.6083*.705/31.1034768,2.5),
 ("EMAMI","COIN_EMAMI","سکه امامی","XAUUSD",8.133*.9/31.1034768,8.0),
 ("BAHAR","COIN_AZADI","سکه بهار آزادی","XAUUSD",8.133*.9/31.1034768,7.0),
 ("NIM","COIN_HALF","نیم سکه","XAUUSD",4.0665*.9/31.1034768,12.0),
 ("ROB","COIN_QUARTER","ربع سکه","XAUUSD",2.03325*.9/31.1034768,18.0),
 ("SILVER999","SILVER999","نقره ۹۹۹ / گرم","XAGUSD",.999/31.1034768,4.0),
 ("COPPER_KG","COPPER_KG","مس / کیلوگرم","COPPER",1/.45359237,3.0),
)
def build_iran_intrinsic_matrix(iran,metals,now):
    """Match quote currency and timestamps; all futures values are indicative proxies."""
    def age(t):
        try:return (now-dt.datetime.fromisoformat(t.replace("Z","+00:00"))).total_seconds()
        except (ValueError,TypeError,AttributeError):return float("inf")
    def fresh(t,max_age=14400):return -300<=age(t)<=max_age
    def positive(v):
        v=num(v)
        return v if v is not None and v>0 else None
    def quote(symbol):
        matches=[q for q in iran.get("fx",[]) if q.get("symbol")==symbol and not q.get("derived") and positive(q.get("price_toman")) and fresh(q.get("captured_at"))]
        return matches[0] if len(matches)==1 else None
    usd=quote("USD_IRR"); usdt=quote("USDT_IRR")
    # USD_PROXY is an explicit tether/peg reference, never a cash USD quote.
    if usd is None:
        usd=next((q for q in iran.get("fx",[]) if q.get("symbol")=="USD_PROXY" and positive(q.get("price_toman")) and q.get("inputs_at") and all(fresh(t) for t in q["inputs_at"])),None)
    rows=[]
    for code,symbol,title,metal,factor,norm in IRAN_VALUATION_SPECS:
        m=metals.get(metal) or {}; unit=m.get("unit","")
        expected="troy oz" if metal!="COPPER" else "lb"
        currency="USDT" if unit.startswith("USDT/"+expected) else "USD" if unit.startswith("USD/"+expected) else None
        fx=usdt if currency=="USDT" else usd if currency=="USD" else None
        mp=positive(m.get("latest_price"))
        valid=bool(fx and mp and m.get("status")=="OK" and not m.get("stale") and fresh(m.get("latest_at")) and abs(age(m["latest_at"])-age(fx["captured_at"]))<=14400)
        foreign=mp*factor if mp and m.get("status")=="OK" and fresh(m.get("latest_at")) and currency else None
        fair=foreign*fx["price_toman"] if valid else None
        q=quote(symbol); market=q["price_toman"] if q else None
        compatible=bool(q and fair and abs(age(q["captured_at"])-age(m["latest_at"]))<=14400 and abs(age(q["captured_at"])-age(fx["captured_at"]))<=14400)
        premium=(market/fair-1)*100 if compatible else None
        verdict=("UNDERVALUED" if premium < -1 else "FAIR_VALUE" if premium<=norm else "ELEVATED" if premium<norm+10 else "OVERHEATED" if premium<=norm+20 else "EXTREME_BUBBLE") if premium is not None else "REFERENCE_ONLY" if fair else "UNAVAILABLE"
        rows.append({"code":code,"symbol":symbol,"name_fa":title,"market_toman":market,"market_rial":market*10 if market else None,"fair_toman":fair,"intrinsic_toman":fair,"intrinsic_rial":fair*10 if fair else None,"bubble_pct":round(premium,4) if premium is not None else None,"bubble_toman":market-fair if compatible else None,"implied_usd_toman":market/foreign if compatible and currency=="USD" else None,"implied_usdt_toman":market/foreign if compatible and currency=="USDT" else None,"foreign_value":foreign,"quote_currency":currency,"norm_pct":norm,"verdict":verdict,"captured_at":q.get("captured_at") if q else None,"market_source":q.get("source") if q else None,"reference_source":m.get("source"),"reference_at":m.get("latest_at"),"fx_source":fx.get("source") if fx else None,"fx_at":fx.get("captured_at") if fx else None,"fx_symbol":fx.get("symbol") if fx else None,"proxy":True})
    gold=metals.get("XAUUSD") or {};silver=metals.get("XAGUSD") or {}
    ratio=None
    if all(m.get("status")=="OK" and not m.get("stale") and fresh(m.get("latest_at")) and positive(m.get("latest_price")) for m in (gold,silver)) and gold.get("unit","").split(" ",1)[0]==silver.get("unit","").split(" ",1)[0] and abs(age(gold["latest_at"])-age(silver["latest_at"]))<=14400:
        ratio=round(gold["latest_price"]/silver["latest_price"],2)
    return {"status":"OK" if all(r["bubble_pct"] is not None for r in rows) else "PARTIAL" if any(r["intrinsic_toman"] is not None for r in rows) else "UNAVAILABLE","rows":rows,"comparisons":rows,"units":{"price":"TOMAN","rial_factor":10},"gold_silver_ratio":ratio,"retrieved_at":iso(now),"max_age_seconds":14400,"coin_pure_grams":8.133*.9,"method":"Metal content reference using futures/perpetual proxies; heuristic premiums, no execution guarantee."}

def iran_intrinsic_self_test():
    now=dt.datetime(2026,1,1,tzinfo=UTC); t=iso(now)
    fx=[{"symbol":"USD_IRR","price_toman":100000,"captured_at":t,"source":"fixture"},{"symbol":"GOLD18","price_toman":7500000,"captured_at":t,"source":"fixture"}]
    metal={"XAUUSD":{"status":"OK","latest_price":3110.34768,"unit":"USD/troy oz (futures proxy; NOT spot)","latest_at":t,"source":"fixture"}}
    r=build_iran_intrinsic_matrix({"fx":fx},metal,now)["rows"][0]
    assert abs(r["intrinsic_toman"]-7500000)<1e-6 and r["bubble_pct"]==0 and r["verdict"]=="FAIR_VALUE"
    assert abs(r["implied_usd_toman"]-100000)<1e-6 and r["intrinsic_rial"]==r["intrinsic_toman"]*10
    assert build_iran_intrinsic_matrix({"fx":fx},metal,now+dt.timedelta(hours=5))["rows"][0]["intrinsic_toman"] is None
    metal["XAUUSD"]["unit"]="USDT/troy oz (perpetual; NOT spot)"
    assert build_iran_intrinsic_matrix({"fx":fx},metal,now)["rows"][0]["intrinsic_toman"] is None

def build(now=None,read=get,macro_fn=collect_macro_snapshot,news_fn=news_snapshot,iran_fn=iran_snapshot,oos_path=None):
    live_clock=now is None
    now=now or utc_now()
    errors={}
    try:
        ranking=top50(now,read)
        if ranking.get('status')=='PARTIAL':errors['top50']='PARTIAL'
    except Exception as exc:
        ranking=None
        errors["top50"]=type(exc).__name__
    def one(s):
        try:return s,perp(s,now,read),None
        except Exception as exc:return s,None,str(exc) if str(exc).startswith("PERP_UNAVAILABLE:") else type(exc).__name__
    with ThreadPoolExecutor(max_workers=4) as pool:
        results=list(pool.map(one,WATCHLIST))
    assets=[]
    for s,row,err in results:
        if row:assets.append(row)
        else:errors["perp:"+s]=err
    try:
        macro=macro_fn()
        # Existing collector verifies order book and expiry; retain only display contract.
        allowed=("series","series_label","title","implied_probability_pct","yes_bid_dollars","yes_ask_dollars","hours_to_close","risk_flag")
        macro={"status":macro.get("status"),"fetched_at_utc":macro.get("fetched_at_utc"),"events":[{k:e.get(k) for k in allowed} for e in macro.get("events",[])[:4]]}
        if macro["status"] not in ("OK","PARTIAL"):errors["macro"]="UNAVAILABLE"
    except Exception as exc:
        macro={"status":"UNAVAILABLE","fetched_at_utc":iso(now),"events":[]}
        errors["macro"]=type(exc).__name__
    metals=metal_snapshot(now,read)
    for symbol,row in metals.items():
        if row["status"]!="OK":errors["metal:"+symbol]=row["status"]
    news=news_fn(now)
    if news.get("degraded"):errors["news"]="UNAVAILABLE"
    liquidity=liquidity_snapshot(now,read)
    if liquidity["status"]!="OK":errors["liquidity"]=liquidity["status"]
    iran=iran_fn(now)
    if iran_fn is iran_snapshot:
        iran=tgju_fallback(iran,utc_now() if live_clock else now,read)
        iran=iran_fx_fallback(iran,metals,utc_now() if live_clock else now,read,ranking)
    iran["intrinsic_matrix"]=build_iran_intrinsic_matrix(iran,metals,utc_now() if live_clock else now)
    if iran["status"]!="OK":errors["iran"]="UNAVAILABLE"
    if iran["fx_status"]!="OK":errors["iran_fx"]=iran["fx_status"]
    us=us_snapshot(now,read)
    if us["quotes_status"]!="OK":errors["us_quotes"]=us["quotes_status"]
    # Reuse bulk OI; one funding query per requested contract. Fetch 1D/1H only for valid 4H instruments.
    context_now=utc_now() if live_clock else now
    def context(row):
        return row,timeframe_observation(row["symbol"],"1Dutc",context_now,read,row["source"]),timeframe_observation(row["symbol"],"1H",context_now,read,row["source"])
    with ThreadPoolExecutor(max_workers=4) as pool:contexts=list(pool.map(context,assets))
    derivatives=derivatives_snapshot(utc_now() if live_clock else now,read)
    alternate=[row for row in assets if row["source"]!="OKX_SWAP"]
    with ThreadPoolExecutor(max_workers=4) as pool:
        for row,d in zip(alternate,pool.map(lambda a:alternate_derivative(a["symbol"],a["source"],utc_now() if live_clock else now,read),alternate)):
            if d.get("source")=="GATE_USDT" and num(d.get("open_interest_usdt")) is not None:
                tether=next((x for x in (ranking or {}).get("items",[]) if x.get("id")=="tether"),None)
                peg=num((tether or {}).get("price_usd"))
                if peg is not None and .8<=peg<=1.2:
                    d.update(open_interest_usd=d["open_interest_usdt"]*peg,oi_fx_source="CoinGecko USDT/USD",oi_fx_at=tether.get("price_at"),status="OK" if d.get("funding_rate_pct") is not None else "PARTIAL")
            derivatives["symbols"][row["symbol"]]=d
    derivatives["source"]="MULTI_VENUE" if alternate else "OKX_SWAP"
    ds=list(derivatives["symbols"].values())
    derivatives["status"]="OK" if ds and all(d["status"]=="OK" for d in ds) else "PARTIAL" if any(d["status"]!="UNAVAILABLE" for d in ds) else "UNAVAILABLE"
    if derivatives["status"]!="OK":errors["derivatives"]=derivatives["status"]
    for row,daily,hourly in contexts:
        add_market_context(row,daily,hourly,derivatives["symbols"].get(row["symbol"],{}))
        for name,value in (("1d",daily),("1h",hourly)):
            if value["status"]!="OK":errors["mtf:"+row["symbol"]+":"+name]=value["status"]
    assets.sort(key=lambda r:(0 if r["side"]!="WAIT" and r["mtf_aligned"] is True else 1 if r["side"]!="WAIT" else 2,r["symbol"]))
    radar=build_radar_and_reports(assets,metals,iran,now)
    observed=public_observations(assets,liquidity,utc_now() if live_clock else now)
    return {"schema":VERSION,"engine_version":"3.2","observations":observed,"derivatives":derivatives,"radar":radar,"reports":radar["cycles"],"iran":iran,"metals":metals,"us":us,"news":news,"liquidity":liquidity,"ts_utc":iso(now),"status":"PARTIAL" if errors else "OK","tokens_used":0,"supabase_reads":0,"market":"PERPETUAL_4H_RESEARCH","assets":assets,"spot_fallback":spot_fallback([s for s in WATCHLIST if s not in {a["symbol"] for a in assets}],ranking,utc_now() if live_clock else now,read),"top50":ranking,"macro":macro,"oos_baseline":read_oos(oos_path),"errors":errors}

def encode(state):
    # Store canonical JSON as text to avoid Python/JS number serialization differences.
    raw=json.dumps(state,ensure_ascii=False,allow_nan=False,sort_keys=True,separators=(",",":"))
    return {"schema":VERSION,"sha256":hashlib.sha256(raw.encode()).hexdigest(),"payload":raw}

def emit(path,state):
    path=Path(path);path.parent.mkdir(parents=True,exist_ok=True)
    data=json.dumps(encode(state),ensure_ascii=False,allow_nan=False,separators=(",",":"))
    with tempfile.NamedTemporaryFile(mode="w",encoding="utf-8",dir=path.parent,delete=False) as f:
        f.write(data);tmp=f.name
    os.replace(tmp,path)

def validate_snapshot(data, *, now=None, fixture=False):
    """Check exact bytes, schema and explicit section contracts, not invented availability."""
    env=json.loads(data)
    if env.get("schema")!=VERSION or not isinstance(env.get("payload"),str):raise ValueError("invalid envelope")
    raw=env["payload"]
    if len(raw.encode())>1_000_000 or hashlib.sha256(raw.encode()).hexdigest()!=env.get("sha256"):raise ValueError("invalid SHA-256")
    s=json.loads(raw,parse_constant=lambda x: (_ for _ in ()).throw(ValueError("nonfinite JSON")))
    if s.get("schema")!=VERSION or s.get("tokens_used")!=0 or s.get("supabase_reads")!=0:raise ValueError("invalid JEV contract")
    age=((now or utc_now())-dt.datetime.fromisoformat(s["ts_utc"].replace("Z","+00:00"))).total_seconds()
    if not -300<=age<=5*3600:raise ValueError("stale JEV")
    for k in ("metals","us","iran","reports","macro","radar","oos_baseline","news","errors"):
        if not isinstance(s.get(k),dict):raise ValueError("missing section "+k)
    if not isinstance(s.get("assets"),list):raise ValueError("missing assets")
    for k in ("XAUUSD","XAGUSD"):
        m=s["metals"].get(k)
        if not isinstance(m,dict) or m.get("symbol")!=k or m.get("status") not in ("OK","STALE","UNAVAILABLE"):raise ValueError("missing metal contract "+k)
        if m["status"] in ("OK","STALE") and (num(m.get("latest_price")) is None or m["latest_price"]<=0 or not m.get("unit") or not m.get("latest_at")):raise ValueError("bad metal quote "+k)
    for k in ("items","funds","fx"):
        if not isinstance(s["iran"].get(k),list):raise ValueError("missing Iran "+k)
    for cycle in ("HOURLY","DEEP4H","DAILY16","NIGHTLY23"):
        row=s["reports"].get(cycle)
        if not isinstance(row,dict) or row.get("status") not in ("SNAPSHOT_VIEW","NO_DATA") or not isinstance(row.get("rows"),list):raise ValueError("missing report "+cycle)
    ranking=s.get("top50")
    if ranking is not None:
        if not isinstance(ranking,dict) or not isinstance(ranking.get("items"),list) or not 1<=len(ranking["items"])<=50:raise ValueError("invalid Top50")
        if any(type(x.get("rank")) is not int or not 1<=x["rank"]<=50 for x in ranking["items"]) or len({x["rank"] for x in ranking["items"]})!=len(ranking["items"]):raise ValueError("invalid actual ranks")
        reserve=ranking.get("reserve_items",[])
        if not isinstance(reserve,list) or len(reserve)+len(ranking["items"])>50 or any(type(x.get("rank")) is not int or not 51<=x["rank"]<=60 or x.get("reserve") is not True for x in reserve):raise ValueError("invalid reserve ranking")
        if len(ranking["items"])<50 and (ranking.get("status")!="PARTIAL" or sorted(ranking.get("missing_ranks",[]))!=sorted(set(range(1,51))-{x["rank"] for x in ranking["items"]})):raise ValueError("unlabelled partial ranking")
    if not isinstance(s["us"].get("symbols"),list) or not isinstance(s["macro"].get("events"),list):raise ValueError("missing catalog")
    return s

SITE_STATE_PATHS=("atlas_state.jev.json","desk/atlas_state.jev.json","docs/atlas_state.jev.json")

def replicate_site(base):
    """Reuse exact validated bytes; never generate or fetch a second market snapshot."""
    base=Path(base)
    data=(base/SITE_STATE_PATHS[0]).read_bytes()
    validate_snapshot(data)
    for name in SITE_STATE_PATHS[1:]:
        dest=base/name
        dest.parent.mkdir(parents=True,exist_ok=True)
        with tempfile.NamedTemporaryFile(dir=dest.parent,delete=False) as f:
            f.write(data);tmp=f.name
        os.replace(tmp,dest)
    return validate_site(base)

def validate_site(base, *, live=False):
    """Validate all published paths; no credentials, Supabase or market downloads."""
    if live:
        base=base.rstrip("/")
        def load(name):
            req=urllib.request.Request(base+"/"+name,headers={"Accept":"application/json","User-Agent":"ATLAS-JEV-Health/3.0","Cache-Control":"no-cache"})
            with urllib.request.urlopen(req,timeout=20) as res:return res.read(2_000_001)
    else:
        def load(name):return (Path(base)/name).read_bytes()
    first=load(SITE_STATE_PATHS[0])
    s=validate_snapshot(first)
    for name in SITE_STATE_PATHS[1:]:
        other=load(name)
        validate_snapshot(other)
        if first!=other:raise ValueError("published snapshot copies differ: "+name)
    print("JEV SHA/schema/paths PASS | status:",s["status"],"| errors:",json.dumps(s["errors"],ensure_ascii=False),"| Iran:",len(s["iran"]["items"]),"| OOS:",s["oos_baseline"].get("status"))
    return s

def self_test():
    iran_intrinsic_self_test()
    iran_bourse_self_test()
    tgju_self_test()
    track_self_test()
    from unittest.mock import patch
    now=dt.datetime(2026,1,1,0,5,tzinfo=UTC)
    end=int(now.timestamp()*1000)//MS*MS
    rows=[[str(end-(260-i)*MS),"100","102","98","100","10","10","1000","1"] for i in range(260)]
    # Open and future data must be ignored, even if supplied by provider.
    rows.append([str(end),"100","102","98","100","10","10","1000","0"])
    def fixture(url,params,headers=None):
        if "/finance/chart/" in url:
            ticker=urllib.parse.unquote(url.rsplit("/",1)[1])
            end_sec=int(now.timestamp())//3600*3600
            return {"chart":{"result":[{"meta":{"symbol":ticker,"currency":"USD"},"timestamp":[end_sec-7200,end_sec-3600,end_sec],"indicators":{"quote":[{"close":[100,101,999]}]}}]}}
        if url.endswith("/open-interest"):
            return {"code":"0","data":[{"instId":s+"-USDT-SWAP","oiUsd":"1000000","ts":str(int(now.timestamp()*1000))} for s in WATCHLIST]}
        if url.endswith("/funding-rate"):
            return {"code":"0","data":[{"instId":params["instId"],"fundingRate":"0.0001","fundingTime":str(int(now.timestamp()*1000)),"ts":str(int(now.timestamp()*1000))}]}
        if url==OKX and params.get("bar") in ("1Dutc","1H"):
            step=86400000 if params["bar"]=="1Dutc" else 3600000
            e=int(now.timestamp()*1000)//step*step
            rr=[[str(e-(260-i)*step),str(100+i),str(102+i),str(99+i),str(101+i),"10","10","1000","1"] for i in range(260)]
            rr.append([str(e),"1","2","1","2","1","1","1","0"])
            return {"code":"0","data":rr}
        if url==CG:
            return [{"id":f"coin-{i}","symbol":f"C{i}","name":f"Coin {i}","current_price":i+1,"market_cap_rank":i+1,"last_updated":iso(now),"price_change_percentage_24h":0} for i in range(50)]
        return {"code":"0","data":rows}
    from types import SimpleNamespace
    raw_tse=[{"symbol":"فولاد","price":2500,"captured_at":iso(now),"value":100,"payload":{"name":"فولاد مبارکه","pct":2}},{"symbol":"طلا","price":5000,"captured_at":iso(now),"payload":{"name":"صندوق طلا","is_fund_hint":True}},{"symbol":"INVALID","price":float("nan")}]
    fake=SimpleNamespace(BRS="fixture",brs_tse_rows=lambda:raw_tse,tsetmc=lambda:[],brs_get=lambda *a,**k:{"currency":[{"symbol":"USD","name":"دلار آزاد","price":100000,"unit":"تومان","time_unix":now.timestamp()},{"symbol":"INVALID","price":123}]},brs_gold_currency_rows=lambda raw:[],_brs_pick_iran_usd=lambda rows:None,_brs_usdt_record=lambda rows:None)
    sample=iran_snapshot(now,fake)
    assert len(sample["items"])==2 and sample["items"][0]["price_toman"]==250 and len(sample["funds"])==1 and sample["funds"][0]["nav"] is None
    assert len(sample["fx"])==1 and sample["fx"][0]["price_toman"]==100000
    fake.brs_tse_rows=lambda:[]
    fake.tsetmc=lambda:raw_tse
    assert iran_snapshot(now,fake)["source"]=="TSETMC"
    fake.tsetmc=lambda:[]
    assert iran_snapshot(now,fake)["status"]=="UNAVAILABLE"
    with patch("urllib.request.urlopen",side_effect=AssertionError("network forbidden in self-test")):
        s=build(now,fixture,lambda:{"status":"OK","fetched_at_utc":iso(now),"events":[]},lambda now:{"items":[],"sources_ok":["fixture"],"degraded":False},lambda now:sample)
    assert len(s["top50"]["items"])==50 and len(s["assets"])==len(WATCHLIST)
    assert all(x["side"]=="WAIT" and x["entry"] is None for x in s["assets"])
    assert s["metals"]["XAUUSD"]["latest_price"]==100 and s["metals"]["XAUUSD"]["instrument"]=="XAU-USDT-SWAP"
    assert s["metals"]["XAUUSD"]["changes"][0]["status"]=="insufficient_history"
    assert s["metals"]["XAUUSD"]["changes"][1]["change_pct"]==0.0
    assert s["metals"]["COPPER"]["latest_price"]==101 and s["metals"]["COPPER"]["proxy"] is True
    assert s["derivatives"]["status"]=="OK" and len(s["derivatives"]["symbols"])==len(WATCHLIST) and s["derivatives"]["symbols"]["BTC"]["funding_rate_pct"]==0.01
    assert s["engine_version"]=="3.2" and all(x["d1_trend"]=="BULLISH" and x["h1_trend"]=="BULLISH" and x["mtf_aligned"] is None for x in s["assets"])
    assert s["assets"][0]["oi_usd"]==1000000 and s["assets"][0]["crowding"]=="NEUTRAL"
    daily=timeframe_observation("BTC","1Dutc",now,fixture);hourly=timeframe_observation("BTC","1H",now,fixture)
    assert daily["closed_at"]==iso(dt.datetime(2026,1,1,tzinfo=UTC)) and daily["price"]==360 and daily["rsi14"]==100
    def gapped(url,params):
        payload=fixture(url,params)
        payload["data"].pop(100)
        return payload
    assert timeframe_observation("BTC","1Dutc",now,gapped)["trend"]=="UNKNOWN"
    assert timeframe_observation("BTC","1H",now,lambda *a: {})["status"]=="UNAVAILABLE"
    for side,expected in (("LONG",True),("SHORT",False),("WAIT",None)):
        a=add_market_context({**s["assets"][0],"side":side},daily,hourly,{})
        assert a["mtf_aligned"] is expected and a["crowding"]=="UNKNOWN" and a["fr_pct"] is None
    def crowded(url,params):
        payload=fixture(url,params)
        if url.endswith("/funding-rate"):payload["data"][0]["fundingRate"]="0.0004"
        return payload
    assert derivatives_snapshot(now,crowded,("BTC",))["symbols"]["BTC"]["crowding"]=="CROWDED_LONG"
    assert derivatives_snapshot(now,lambda *a: {},("BTC",))["symbols"]["BTC"]["crowding"]=="UNKNOWN"
    assert s["tokens_used"]==s["supabase_reads"]==0 and s["oos_baseline"]["status"]=="AWAITING_EVIDENCE"
    assert len(s["radar"]["risk_radar"])>0 and s["reports"]["HOURLY"]["last_run_utc"] is None
    assert s["reports"]["DEEP4H"]["status"]=="SNAPSHOT_VIEW"
    assert hashlib.sha256(encode(s)["payload"].encode()).hexdigest()==encode(s)["sha256"]
    with tempfile.TemporaryDirectory() as d:
        p=Path(d)/"state.json";emit(p,s);assert json.loads(p.read_text())==encode(s);assert validate_snapshot(p.read_bytes(),now=now)["schema"]==VERSION
    bad=build(now,lambda *a,**k: {},lambda:{"status":"UNAVAILABLE","events":[]},lambda now:{"items":[],"degraded":True},lambda now:{"status":"UNAVAILABLE","fx_status":"UNAVAILABLE","items":[],"funds":[],"fx":[]})
    assert bad["status"]=="PARTIAL" and bad["top50"] is None and not bad["assets"]
    print("JEV offline contracts PASS")

def read_report_receipt(path,now):
    if not path:return {"status":"UNVERIFIED"}
    try:
        x=json.loads(Path(path).read_text());stamp=dt.datetime.fromisoformat(x["acknowledged_at"].replace("Z","+00:00"))
        snap=dt.datetime.fromisoformat(x["snapshot_at"].replace("Z","+00:00"))
        if x.get("status")!="API_ACKNOWLEDGED" or not 0<=(now-stamp).total_seconds()<=86400 or not 0<=(stamp-snap).total_seconds()<=18000 or type(x.get("accepted_messages")) is not int or not 1<=x["accepted_messages"]<=100 or not re.fullmatch(r"[0-9]{1,24}",str(x.get("run_id",""))):raise ValueError("receipt")
        return {k:x[k] for k in ("status","acknowledged_at","snapshot_at","accepted_messages","run_id")}
    except Exception:return {"status":"UNVERIFIED"}

# Prospective paper outcome ledger. No historical reconstruction or real execution claim.
TRACK_POLICY="4H_OHLC_ENTRY_TP2_SL_V1"
def load_previous_track(path):
    if not path:return None
    env=json.loads(Path(path).read_bytes())
    raw=env.get("payload")
    if env.get("schema")!=VERSION or not isinstance(raw,str) or len(raw.encode())>1_000_000 or hashlib.sha256(raw.encode()).hexdigest()!=env.get("sha256"):raise ValueError("previous JEV integrity")
    s=json.loads(raw)
    if s.get("schema")!=VERSION:raise ValueError("previous JEV schema")
    tr=s.get("track_record")
    if tr is not None and (tr.get("policy")!=TRACK_POLICY or not isinstance(tr.get("entries"),list)):raise ValueError("previous track contract")
    return tr

def track_bar(item,bar):
    t,o,h,l,c,v=bar
    side=item["side"];e,sl,t1,t2=(item[k] for k in ("entry","sl","tp1","tp2"))
    long=side=="LONG";stop=l<=sl if long else h>=sl;one=h>=t1 if long else l<=t1;target=h>=t2 if long else l<=t2
    end=iso(dt.datetime.fromtimestamp((t+MS)/1000,UTC))
    def close(status,r=None,price=None):
        item.update(status=status,result_r=r,close_price=price,closed_at=end)
    if item["status"]=="PENDING":
        if not l<=e<=h:return
        item.update(status="OPEN",filled_at=end)
        if stop or one or target:close("AMBIGUOUS_ENTRY_BAR");return
    elif item["status"]=="OPEN":
        if (o<=sl if long else o>=sl):
            close("SL_HIT",round(-abs(o-e)/abs(e-sl),6),o);return
        if (o>=t2 if long else o<=t2):
            item["tp1_hit"]=True;close("TP2_HIT",round(abs(t2-e)/abs(e-sl),6),t2);return
        if stop and target:close("AMBIGUOUS_EXIT_BAR");return
        if stop:
            if one and not item.get("tp1_hit"):item["tp1_order_unknown"]=True
            close("SL_HIT",-1.0,sl);return
        if one:item["tp1_hit"]=True
        if target:close("TP2_HIT",round(abs(t2-e)/abs(e-sl),6),t2)

def eligible_track(a):
    values=[num(a.get(k)) for k in ("entry","sl","tp1","tp2")]
    if any(v is None or v<=0 for v in values):return False
    e,sl,t1,t2=values;side=a.get("side")
    return bool(a.get("paper_only") is True and a.get("mtf_aligned") is True and a.get("source") in PERP_PROVIDERS and a.get("source")!="GATE_USDT" and a.get("instrument")==perp_instrument(a["symbol"],a["source"]) and re.fullmatch(r"[a-f0-9]{32}",str(a.get("signal_id",""))) and (sl<e<t1<t2 if side=="LONG" else t2<t1<e<sl if side=="SHORT" else False) and abs(t2-e)/abs(e-sl)>=2)

def evaluate_track_record(assets,previous,now,read=get):
    entries=[dict(x) for x in (previous or {}).get("entries",[])]
    ids={x["id"] for x in entries}
    if len(ids)!=len(entries):raise ValueError("duplicate persisted signal id")
    cache={}
    for x in entries:
        if x["status"] not in ("PENDING","OPEN"):continue
        key=(x["symbol"],x["source"])
        try:
            if key not in cache:cache[key]=perp_bars(key[0],"4H",now,read,key[1],min_bars=1)
            bars=cache[key]
            if not bars:raise ValueError("no bars")
            cursor=x["next_bar_ms"]
            if bars[0][0]>cursor:raise ValueError("history gap")
            x["observation_status"]="OK"
            for bar in bars:
                if bar[0]<cursor:continue
                if bar[0]!=x["next_bar_ms"]:raise ValueError("history gap")
                if x["status"]=="PENDING" and bar[0]>=x["first_bar_ms"]+6*MS:
                    x.update(status="EXPIRED_UNFILLED",closed_at=iso(dt.datetime.fromtimestamp(bar[0]/1000,UTC)));break
                track_bar(x,bar);x["next_bar_ms"]=bar[0]+MS
                if x["status"] not in ("PENDING","OPEN"):break
                if x["status"]=="OPEN" and bar[0]>=x["first_bar_ms"]+180*MS:
                    x.update(status="EXPIRED_OPEN",closed_at=iso(dt.datetime.fromtimestamp((bar[0]+MS)/1000,UTC)));break
        except Exception:
            x["observation_status"]="GAP_OR_UNAVAILABLE"
    active={x["symbol"] for x in entries if x["status"] in ("PENDING","OPEN")}
    for a in assets:
        if len(entries)>=1000:break
        if not eligible_track(a) or a["signal_id"] in ids or a["symbol"] in active:continue
        try:
            close=dt.datetime.fromisoformat(a["candle_closed_at"].replace("Z","+00:00"))
            if not 0<=(now-close).total_seconds()<=14400:continue
        except (ValueError,TypeError,KeyError,AttributeError):continue
        first=((int(now.timestamp()*1000)+MS-1)//MS)*MS
        x={k:a[k] for k in ("symbol","source","instrument","side","entry","sl","tp1","tp2","candle_closed_at")}
        x.update(id=a["signal_id"],issued_at=iso(now),first_bar_ms=first,next_bar_ms=first,status="PENDING",result_r=None,tp1_hit=False,observation_status="OK")
        entries.append(x);ids.add(x["id"]);active.add(x["symbol"])
    closed=[x for x in entries if x["status"] in ("SL_HIT","TP2_HIT") and num(x.get("result_r")) is not None]
    wins=sum(x["result_r"]>0 for x in closed)
    return {"policy":TRACK_POLICY,"status":"CAPACITY_REACHED" if len(entries)>=1000 else "PROSPECTIVE_PAPER","started_at":(previous or {}).get("started_at") or iso(now),"total_closed":len(closed),"open_count":sum(x["status"]=="OPEN" for x in entries),"pending_count":sum(x["status"]=="PENDING" for x in entries),"excluded_count":sum(x["status"] not in ("OPEN","PENDING","SL_HIT","TP2_HIT") for x in entries),"gap_count":sum(x.get("observation_status")=="GAP_OR_UNAVAILABLE" for x in entries),"win_rate_pct":round(100*wins/len(closed),2) if closed else None,"net_r":round(sum(x["result_r"] for x in closed),6) if closed else None,"gross_only":True,"entries":entries}

def build_persian_brief(assets,iran,track):
    def f(v):
        v=num(v)
        return "ناموجود" if v is None else format(v,",.6g") if abs(v)<1 else format(v,",.2f")
    btc=next((x for x in assets if x.get("symbol")=="BTC"),None)
    trends={"BULLISH":"صعودی","BEARISH":"نزولی","UNKNOWN":"نامشخص"}
    headline=("بیت‌کوین: "+f(btc.get("price"))+" USDT | روند روزانه: "+trends.get(btc.get("d1_trend"),"نامشخص")+" | RSI چهار ساعته: "+f(btc.get("rsi"))) if btc else "داده معتبر بیت‌کوین در دسترس نیست."
    active=[a for a in assets if eligible_track(a)]
    crypto=("ستاپ‌های پژوهشی همسو (نه سفارش واقعی): "+str(len(active))+"\n"+"\n".join(f"{a['symbol']} {a['side']} | ورود {f(a['entry'])} | SL {f(a['sl'])} | TP1 {f(a['tp1'])} | TP2 {f(a['tp2'])}" for a in active[:5])) if active else "WAIT: ستاپ پژوهشی همسو در داده موجود ثبت نشده است."
    matrix=(iran.get("intrinsic_matrix") or {}).get("rows",[])
    iran_text="\n".join(f"{r['name_fa']}: بازار {f(r.get('market_toman'))} | مرجع {f(r.get('intrinsic_toman'))} تومان | حباب {f(r.get('bubble_pct'))}%" for r in matrix if r.get("code") in ("GOLD18","EMAMI","SILVER999","COPPER_KG")) or "داده ارزش‌گذاری در دسترس نیست."
    track_text=f"کارنامه آزمایشی آینده‌نگر: بسته {track['total_closed']} | باز {track['open_count']} | در انتظار ورود {track['pending_count']} | مبهم/منقضی {track['excluded_count']} | نرخ برد {f(track['win_rate_pct'])}% | مجموع ناخالص {f(track['net_r'])}R (بدون کارمزد و لغزش)"
    return {"headline":headline,"crypto_text":crypto,"iran_text":iran_text,"track_text":track_text}

def track_self_test():
    item={"side":"LONG","entry":100,"sl":95,"tp1":110,"tp2":115,"status":"PENDING","result_r":None}
    track_bar(item,(0,100,103,99,102,1));assert item["status"]=="OPEN"
    track_bar(item,(MS,102,111,101,110,1));assert item["status"]=="OPEN" and item["tp1_hit"]
    track_bar(item,(2*MS,110,116,109,115,1));assert item["status"]=="TP2_HIT" and item["result_r"]==3
    ambiguous={"side":"SHORT","entry":100,"sl":105,"tp1":90,"tp2":85,"status":"OPEN"}
    track_bar(ambiguous,(0,100,106,84,100,1));assert ambiguous["status"]=="AMBIGUOUS_EXIT_BAR" and ambiguous["result_r"] is None
    pending={"side":"LONG","entry":100,"sl":95,"tp1":110,"tp2":115,"status":"PENDING"}
    track_bar(pending,(0,101,112,94,105,1));assert pending["status"]=="AMBIGUOUS_ENTRY_BAR"
    gap={"side":"LONG","entry":100,"sl":95,"tp1":110,"tp2":115,"status":"OPEN"}
    track_bar(gap,(0,90,94,88,92,1));assert gap["result_r"]==-2


def main():
    p=argparse.ArgumentParser()
    p.add_argument("--output",default="atlas_state.jev.json")
    p.add_argument("--self-test",action="store_true")
    p.add_argument("--oos-dir",default=None)
    p.add_argument("--report-receipt",default=None)
    p.add_argument("--previous-state",default=None)
    p.add_argument("--validate-site",default=None)
    p.add_argument("--replicate-site",default=None)
    p.add_argument("--validate-live",default=None)
    args=p.parse_args()
    if args.replicate_site:replicate_site(args.replicate_site)
    elif args.validate_site:validate_site(args.validate_site)
    elif args.validate_live:validate_site(args.validate_live,live=True)
    elif args.self_test:self_test()
    else:
        state=build(oos_path=args.oos_dir);state["telegram_report"]=read_report_receipt(args.report_receipt,utc_now())
        previous=load_previous_track(args.previous_state)
        state["track_record"]=evaluate_track_record(state["assets"],previous,utc_now())
        state["persian_brief"]=build_persian_brief(state["assets"],state["iran"],state["track_record"])
        emit(args.output,state)
        print("JEV 3.2 coverage:",json.dumps({"perpetual_venues":{v:sum(a["source"]==v for a in state["assets"]) for v in PERP_PROVIDERS},"spot_only":len(state.get("spot_fallback",[])),"fx_sources":{a["symbol"]:a.get("source") for a in state["iran"]["fx"]},"derivatives":state["derivatives"]["status"],"errors":state["errors"]},ensure_ascii=False))
        print("JEV:",state["status"],"perp:",len(state["assets"]),"top50:",state["top50"] is not None,"iran:",len(state["iran"]["items"]),"iran_source:",state["iran"]["source"],"fx:",len(state["iran"]["fx"]),"funds:",len(state["iran"]["funds"]),"iran_errors:",state["iran"]["errors"])

if __name__=="__main__":main()
