"""ATLAS JEV = JSON Event state, deterministic, no LLM or Supabase access.
Public-only data. Reuse the canonical perpetual and macro calculations.
"""
import argparse
import datetime as dt
import hashlib
import json
import math
import os
import re
import tempfile
import time
import urllib.parse
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from atlas_futures_v2 import MS, candles, indicators, make_setup
from atlas_macro_events import collect_macro_snapshot

WATCHLIST = ("BTC","ETH","BNB","ADA","SUI","SOL","LINK","DOGE","CAKE","XRP","TRX","TON","HYPE","RENDER","DOT","HBAR","MON","ZEC","AAVE","LAB","POL")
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

def top50(now, read=get):
    key=os.getenv("COINGECKO_API_KEY","").strip()
    rows=read(CG,{"vs_currency":"usd","order":"market_cap_desc","per_page":50,"page":1,"sparkline":"false","price_change_percentage":"24h"},{"x-cg-demo-api-key":key} if key else {})
    if not isinstance(rows,list) or len(rows)!=50:
        raise ValueError("incomplete ranking")
    result=[]
    ids=set()
    for i,x in enumerate(rows):
        symbol=str(x.get("symbol","")).upper()
        cid=str(x.get("id",""))
        p=num(x.get("current_price"))
        rank=x.get("market_cap_rank")
        updated=dt.datetime.fromisoformat(str(x.get("last_updated","")).replace("Z","+00:00"))
        age=(now-updated).total_seconds()
        if not cid or cid in ids or not re.fullmatch(r"[A-Z0-9._-]{1,24}",symbol) or p is None or p<=0 or type(rank) is not int or rank<1 or not -300<=age<=3600:
            raise ValueError("invalid or stale ranking")
        ids.add(cid)
        result.append({"rank":i+1,"id":cid,"symbol":symbol,"name":str(x.get("name",symbol))[:100],"price_usd":p,"market_cap_rank":rank,"price_change_24h":num(x.get("price_change_percentage_24h")),"decision":"WAIT","direction":None,"entry":None,"sl":None,"tp1":None,"tp2":None,"rr":None,"reasons":["Public spot price only; no verified canonical spot setup in this independent feed."],"signal_at":None,"price_source":"CoinGecko","price_at":iso(updated),"signal_source":None,"chart":"https://www.tradingview.com/chart/?symbol="+urllib.parse.quote("BINANCE:"+symbol+"USDT",safe="")})
    return {"checked_at":iso(now),"ranking_source":"CoinGecko","timeframe":"4h","signal_data_available":False,"items":result,"eligible":0,"paper_only":True,"method":"Spot ranking only; separate OKX perpetual research below."}

def perp(symbol,now,read=get):
    payload=read(OKX,{"instId":symbol+"-USDT-SWAP","bar":"4H","limit":260})
    if payload.get("code")!="0":
        raise ValueError("exchange unavailable")
    now_ms=int(now.timestamp()*1000)
    raw=[]
    for row in payload.get("data",[]):
        if len(row)>=9 and str(row[8])=="1":
            raw.append([*row[:5],row[7]])
    bars=candles(raw,now_ms)
    if len(bars)<220 or not 0<=now_ms-(bars[-1][0]+MS)<=MS+300000:
        raise ValueError("insufficient or stale closed candles")
    x=indicators(bars)
    setup=make_setup(symbol,"OKX_SWAP",bars,now_ms)
    out={"symbol":symbol,"instrument":symbol+"-USDT-SWAP","source":"OKX_SWAP","candle_closed_at":iso(dt.datetime.fromtimestamp((bars[-1][0]+MS)/1000,UTC)),"price":x["price"],"rsi":x["rsi14"],"side":"WAIT","entry":None,"sl":None,"tp1":None,"tp2":None,"rr":None,"paper_only":True}
    if setup:
        e,sl,t1,t2=(setup[k] for k in ("entry","sl","tp1","tp2"))
        rr=abs(t2-e)/abs(e-sl) if e!=sl else 0
        side=setup["side"]
        valid=(sl<e<t1<t2 if side=="LONG" else t2<t1<e<sl if side=="SHORT" else False)
        if valid and rr>=2 and min(e,sl,t1,t2)>0:
            out.update(side=side,entry=e,sl=sl,tp1=t1,tp2=t2,rr=rr,signal_id=setup["id"],model_version=setup["model_version"])
    return out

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

def metal_snapshot(now,read=get):
    rows={}
    for symbol in METAL_FUTURES:
        try:rows[symbol]=metal_history(symbol,now,read)
        except Exception as exc:rows[symbol]={"symbol":symbol,"status":"UNAVAILABLE","error":type(exc).__name__}
    return rows

def build(now=None,read=get,macro_fn=collect_macro_snapshot):
    now=now or utc_now()
    errors={}
    try:
        ranking=top50(now,read)
    except Exception as exc:
        ranking=None
        errors["top50"]=type(exc).__name__
    def one(s):
        try:return s,perp(s,now,read),None
        except Exception as exc:return s,None,type(exc).__name__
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
    return {"schema":VERSION,"metals":metals,"ts_utc":iso(now),"status":"PARTIAL" if errors else "OK","tokens_used":0,"supabase_reads":0,"market":"PERPETUAL_4H_RESEARCH","assets":assets,"top50":ranking,"macro":macro,"oos_baseline":{"status":"NOT_INCLUDED","reason":"Empirical funding and OOS evidence belong to the separate 18-month audited research workflow."},"errors":errors}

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

def self_test():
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
        if url==CG:
            return [{"id":f"coin-{i}","symbol":f"C{i}","name":f"Coin {i}","current_price":i+1,"market_cap_rank":i+1,"last_updated":iso(now),"price_change_percentage_24h":0} for i in range(50)]
        return {"code":"0","data":rows}
    with patch("urllib.request.urlopen",side_effect=AssertionError("network forbidden in self-test")):
        s=build(now,fixture,lambda:{"status":"OK","fetched_at_utc":iso(now),"events":[]})
    assert len(s["top50"]["items"])==50 and len(s["assets"])==len(WATCHLIST)
    assert all(x["side"]=="WAIT" and x["entry"] is None for x in s["assets"])
    assert s["metals"]["XAUUSD"]["latest_price"]==101 and s["metals"]["XAUUSD"]["proxy"] is True
    assert s["metals"]["XAUUSD"]["changes"][0]["change_pct"]==1.0
    assert s["tokens_used"]==s["supabase_reads"]==0 and s["oos_baseline"]["status"]=="NOT_INCLUDED"
    assert hashlib.sha256(encode(s)["payload"].encode()).hexdigest()==encode(s)["sha256"]
    with tempfile.TemporaryDirectory() as d:
        p=Path(d)/"state.json";emit(p,s);assert json.loads(p.read_text())==encode(s)
    bad=build(now,lambda *a,**k: {},lambda:{"status":"UNAVAILABLE","events":[]})
    assert bad["status"]=="PARTIAL" and bad["top50"] is None and not bad["assets"]
    print("JEV offline contracts PASS")

def main():
    p=argparse.ArgumentParser()
    p.add_argument("--output",default="atlas_state.jev.json")
    p.add_argument("--self-test",action="store_true")
    args=p.parse_args()
    if args.self_test:self_test()
    else:
        state=build();emit(args.output,state)
        print("JEV:",state["status"],"perp:",len(state["assets"]),"top50:",state["top50"] is not None)

if __name__=="__main__":main()
