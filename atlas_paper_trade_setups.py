"""Publish the same verified JEV 4H research candidates as the public Desk.
No database access, no live orders, no claim of validated profitability.
"""
import argparse
import csv
import datetime as dt
import io
import json
import math
import os
import re
import urllib.parse
import urllib.request
from pathlib import Path
from atlas_core import validate_snapshot, WATCHLIST, UTC, MS, utc_now, PERP_PROVIDERS, perp_instrument, perp, timeframe_observation, add_market_context, derivatives_snapshot
from concurrent.futures import ThreadPoolExecutor

COLS=("symbol","tf","status","side","price","entry","sl","tp1","tp2","rr","mtf_aligned","fr_pct","oi_usd","crowding","source","candle_closed_at","signal_id","reason")

def extract(state, now):
    """Reject stale, ambiguous, or invalid plans; never infer missing levels."""
    if state.get("market")!="PERPETUAL_4H_RESEARCH":
        raise ValueError("unexpected market")
    rows=state["assets"]
    symbols=[a.get("symbol") for a in rows if isinstance(a,dict)]
    if len(symbols)!=len(rows) or len(set(symbols))!=len(symbols):
        raise ValueError("duplicate or malformed asset")
    expected=int(now.timestamp()*1000)//MS*MS
    outputs=[]
    for a in rows:
        symbol=a.get("symbol")
        if symbol not in WATCHLIST:raise ValueError("unexpected symbol")
        def number(k):
            v=a.get(k)
            return v if type(v) in (int,float) and math.isfinite(v) else None
        row=dict(symbol=symbol,tf="4h",status="UNAVAILABLE",side="WAIT",source=None,reason="INVALID_OR_STALE_CANDLE")
        outputs.append(row)
        try:
            closed=dt.datetime.fromisoformat(a["candle_closed_at"].replace("Z","+00:00"))
            if closed.tzinfo is None:continue
            if int(closed.timestamp()*1000)!=expected:continue
        except (ValueError,TypeError,KeyError,AttributeError,OverflowError):continue
        p=number("price")
        if a.get("paper_only") is not True or a.get("source") not in PERP_PROVIDERS or a.get("instrument")!=perp_instrument(symbol,a.get("source")) or p is None or p<=0:continue
        row.update(source=a["source"],price=p,candle_closed_at=closed.isoformat(),status="WAIT",reason="NO_RESEARCH_SETUP")
        if a.get("source")=="GATE_USDT":
            row.update(reason="OBSERVATION_ONLY");continue
        if a.get("side")=="WAIT":continue
        side=a.get("side")
        e,sl,t1,t2=(number(k) for k in ("entry","sl","tp1","tp2"))
        if any(v is None or v<=0 for v in (e,sl,t1,t2)) or not (sl<e<t1<t2 if side=="LONG" else t2<t1<e<sl if side=="SHORT" else False):
            row.update(status="UNAVAILABLE",reason="INVALID_GEOMETRY");continue
        rr=abs(t2-e)/abs(e-sl)
        if not math.isfinite(rr) or rr<2 or not isinstance(a.get("signal_id"),str) or not re.fullmatch(r"[a-f0-9]{32}",a["signal_id"]):
            row.update(status="UNAVAILABLE",reason="INVALID_RR_OR_ID");continue
        aligned=a.get("mtf_aligned")
        row.update(status="RESEARCH_ONLY",side=side,entry=e,sl=sl,tp1=t1,tp2=t2,rr=rr,mtf_aligned=aligned if type(aligned) is bool else None,fr_pct=number("fr_pct"),oi_usd=number("oi_usd"),crowding=a.get("crowding") if a.get("crowding") in ("NEUTRAL","CROWDED_LONG","CROWDED_SHORT") else "UNKNOWN",signal_id=a["signal_id"],reason="UNVALIDATED_STRATEGY")
    for sym in WATCHLIST:
        if sym not in symbols:outputs.append(dict(symbol=sym,tf="4h",status="UNAVAILABLE",side="WAIT",source=None,reason="MISSING_IN_JEV"))
    return sorted(outputs,key=lambda x:(0 if x["status"]=="RESEARCH_ONLY" and x.get("mtf_aligned") is True else 1 if x["status"]=="RESEARCH_ONLY" else 2 if x["status"]=="WAIT" else 3,x["symbol"]))

def recover_current_research(now, observe=perp, context=timeframe_observation, derivatives=derivatives_snapshot):
    """Report-local recovery only; same 4H strategy, no JEV or ledger mutation."""
    def one(symbol):
        try:return observe(symbol,now),None
        except Exception as exc:return None,type(exc).__name__
    with ThreadPoolExecutor(max_workers=6) as pool:
        results=list(pool.map(one,WATCHLIST))
    assets=[row for row,_ in results if row is not None]
    failures={symbol:error for symbol,(_,error) in zip(WATCHLIST,results) if error}
    # Enrichment is optional; failure is explicit and never manufactures alignment.
    try:ds=derivatives(utc_now(),symbols=[a["symbol"] for a in assets]).get("symbols",{}) if assets else {}
    except Exception:ds={}
    def enrich(row):
        source=row["source"]
        def tf(bar):
            try:return context(row["symbol"],bar,utc_now(),source=source)
            except Exception:return {"status":"UNAVAILABLE","trend":"UNKNOWN"}
        # Existing derivatives_snapshot is OKX-only; never attribute OKX funding
        # or OI to a different venue.
        deriv=ds.get(row["symbol"],{}) if source=="OKX_SWAP" else {}
        return add_market_context(row,tf("1Dutc"),tf("1H"),deriv)
    with ThreadPoolExecutor(max_workers=6) as pool:
        assets=list(pool.map(enrich,assets))
    return {"market":"PERPETUAL_4H_RESEARCH","ts_utc":now.isoformat(),"assets":assets,
            "report_source":"REPORT_LOCAL_CURRENT_CANDLES","recovery_errors":failures}

def choose_research(path,now,recover=False):
    error=None
    try:
        state=validate_snapshot(Path(path).read_bytes(),now=now)
        rows=extract(state,now)
        if any(x["status"]!="UNAVAILABLE" for x in rows) or not recover:return state,rows
        error="NO_CURRENT_CLOSED_CANDLES_IN_CANONICAL_JEV"
    except (OSError,ValueError,KeyError,TypeError) as exc:
        if not recover:raise
        error="CANONICAL_JEV_"+type(exc).__name__
    print("PAPER_RESEARCH_RECOVERY:",error,flush=True)
    state=recover_current_research(utc_now())
    rows=extract(state,utc_now())
    state["canonical_issue"]=error
    return state,rows

def report(rows,state):
    counts={s:sum(x["status"]==s for x in rows) for s in ("RESEARCH_ONLY","WAIT","UNAVAILABLE")}
    lines=["ATLAS | 4H PAPER RESEARCH", "Snapshot UTC: "+state["ts_utc"],"Unvalidated candidates; NOT execution instructions. No live orders.",f'Coverage: {len(rows)-counts["UNAVAILABLE"]}/{len(rows)} | research {counts["RESEARCH_ONLY"]} | WAIT {counts["WAIT"]} | unavailable {counts["UNAVAILABLE"]}']
    lines.insert(2,"Source: "+state.get("report_source","CANONICAL_PUBLIC_JEV"))
    if state.get("canonical_issue"):lines.insert(3,"Canonical recovery reason: "+state["canonical_issue"])
    for x in rows:
        if x["status"]!="RESEARCH_ONLY":continue
        aligned="ALIGNED" if x.get("mtf_aligned") is True else "AGAINST" if x.get("mtf_aligned") is False else "UNKNOWN"
        venue={"OKX_SWAP":"OKX","BYBIT_LINEAR":"BYBIT","BINANCE_FAPI":"BINANCE"}[x["source"]]
        lines.append(f'{x["symbol"]} {x["side"]} | {x["source"]} | {aligned} | Entry {x["entry"]:.8g} SL {x["sl"]:.8g} TP1 {x["tp1"]:.8g} TP2 {x["tp2"]:.8g} | RR(TP2) {x["rr"]:.2f} | {x["candle_closed_at"]}\nhttps://www.tradingview.com/chart/?symbol={venue}%3A{x["symbol"]}USDT.P')
    if not counts["RESEARCH_ONLY"]:lines.append("NO TRADE: no valid fresh research candidate; unavailable is not WAIT.")
    return "\n".join(lines),counts

def request(url,headers=None,data=None):
    try:
        with urllib.request.urlopen(urllib.request.Request(url,headers=headers or {},data=data),timeout=30) as resp:
            return json.load(resp)
    except Exception as exc:
        # Never expose a bot token embedded in the transport URL.
        raise RuntimeError("Telegram transport failed: "+type(exc).__name__) from None

def main():
    parser=argparse.ArgumentParser()
    parser.add_argument("--state",default="atlas_state.jev.json")
    parser.add_argument("--output",default="paper_setups")
    parser.add_argument("--recover-current",action="store_true",help="Fetch current 4H research from public exchanges if canonical JEV has no usable candle coverage")
    args=parser.parse_args()
    now=utc_now()
    state,outputs=choose_research(args.state,now,args.recover_current)
    now=utc_now()
    outputs=extract(state,now)
    msg,counts=report(outputs,state)
    print(msg)
    csvbuf=io.StringIO()
    writer=csv.DictWriter(csvbuf,fieldnames=COLS,extrasaction="ignore")
    writer.writeheader();writer.writerows(outputs)
    out=Path(args.output);out.mkdir(parents=True,exist_ok=True)
    (out/"atlas_paper_setups.csv").write_bytes(csvbuf.getvalue().encode("utf-8-sig"))
    (out/"atlas_paper_setups.txt").write_text(msg,encoding="utf-8")
    (out/"atlas_paper_setups.json").write_text(json.dumps({"snapshot_at":state["ts_utc"],"counts":counts,"rows":outputs,"report_source":state.get("report_source","CANONICAL_PUBLIC_JEV"),"canonical_issue":state.get("canonical_issue"),"recovery_errors":state.get("recovery_errors",{})},ensure_ascii=False,allow_nan=False),encoding="utf-8")
    def multipart(method,filename,blob,mime,caption):
     import uuid
     boundary="ATLAS"+uuid.uuid4().hex
     chunks=[]
     for name,value in (("chat_id",chat),("caption",caption)):
      chunks.append(("--"+boundary+"\r\nContent-Disposition: form-data; name=\""+name+"\"\r\n\r\n"+str(value)+"\r\n").encode())
     field="photo" if method=="sendPhoto" else "document"
     chunks.append(("--"+boundary+"\r\nContent-Disposition: form-data; name=\""+field+"\"; filename=\""+filename+"\"\r\nContent-Type: "+mime+"\r\n\r\n").encode())
     chunks.extend((blob,b"\r\n",("--"+boundary+"--\r\n").encode()))
     result=request("https://api.telegram.org/bot"+token+"/"+method,headers={"Content-Type":"multipart/form-data; boundary="+boundary},data=b"".join(chunks))
     if result.get("ok") is not True:raise RuntimeError("Telegram "+method+" rejected")
     return result
    def render_png():
     import matplotlib
     matplotlib.use("Agg")
     import matplotlib.pyplot as plt
     from matplotlib.backends.backend_agg import FigureCanvasAgg
     fig,ax=plt.subplots(figsize=(14,max(4,2+0.35*min(len(outputs),30))),dpi=140)
     ax.axis("off")
     headers=["Asset","TF","Status / side","Price","Entry","SL","TP1","TP2"]
     def fmt(v):return "" if v is None else f"{v:.7g}" if isinstance(v,(float,int)) else str(v)
     cells=[[fmt(x.get("symbol")),fmt(x.get("tf")),x["side"]+" (research)" if x["status"]=="RESEARCH_ONLY" else x["status"],*[fmt(x.get(k)) for k in ("price","entry","sl","tp1","tp2")]] for x in outputs[:30]]
     if not cells:cells=[["NO DATA"]+[""]*7]
     table=ax.table(cellText=cells,colLabels=headers,loc="center",cellLoc="center")
     table.auto_set_font_size(False);table.set_fontsize(9);table.scale(1,1.4)
     fig.suptitle("ATLAS | PAPER SETUPS | "+now.strftime("%Y-%m-%d %H:%M UTC"),fontsize=14)
     buf=io.BytesIO();fig.savefig(buf,format="png",bbox_inches="tight");plt.close(fig)
     return buf.getvalue()

    png=render_png()
    (out/"atlas_paper_setups.png").write_bytes(png)
    if counts["UNAVAILABLE"]==len(outputs):
        (out/"telegram_report_status.json").write_text(json.dumps({"status":"NO_CURRENT_CANDLE_COVERAGE","snapshot_at":state["ts_utc"],"report_source":state.get("report_source","CANONICAL_PUBLIC_JEV")}),encoding="utf-8")
        raise RuntimeError("No current closed-candle coverage; evidence saved; no Telegram setup sent")
    if os.getenv("ATLAS_PAPER_TELEGRAM","0")=="1":
        token=os.getenv("TELEGRAM_TOKEN","").strip()
        targets=list(dict.fromkeys(c.strip() for c in (os.getenv("TELEGRAM_CHAT_ID",""),os.getenv("TELEGRAM_GROUP_CHAT_ID","")) if c.strip()))
        if not token or not targets:raise RuntimeError("Telegram configuration missing")
        receipts=[]
        for index,chat in enumerate(targets):
            for method,filename,blob,mime in (("sendDocument","atlas_paper_setups.csv",csvbuf.getvalue().encode("utf-8-sig"),"text/csv"),("sendPhoto","atlas_paper_setups.png",png,"image/png")):
                result=multipart(method,filename,blob,mime,"ATLAS PAPER RESEARCH")
                mid=result.get("result",{}).get("message_id")
                if type(mid) is not int or mid<=0:raise RuntimeError("Telegram receipt missing")
                receipts.append({"destination_index":index,"method":method,"message_id":mid})
                (out/"telegram_receipts.json").write_text(json.dumps(receipts),encoding="utf-8")
            for part in [msg[i:i+3500] for i in range(0,len(msg),3500)]:
                result=request("https://api.telegram.org/bot"+token+"/sendMessage",data=urllib.parse.urlencode({"chat_id":chat,"text":part}).encode())
                mid=result.get("result",{}).get("message_id")
                if result.get("ok") is not True or type(mid) is not int or mid<=0:raise RuntimeError("Telegram send rejected")
                receipts.append({"destination_index":index,"method":"sendMessage","message_id":mid})
                (out/"telegram_receipts.json").write_text(json.dumps(receipts),encoding="utf-8")
        (out/"telegram_report_status.json").write_text(json.dumps({"status":"API_ACKNOWLEDGED","snapshot_at":state["ts_utc"],"acknowledged_at":utc_now().isoformat(),"accepted_messages":len(receipts),"run_id":os.getenv("GITHUB_RUN_ID",""),"report_source":state.get("report_source","CANONICAL_PUBLIC_JEV")}),encoding="utf-8")
        print("Telegram acknowledged:",len(receipts),"messages")
    else:print("Telegram disabled; local artifacts only")

if __name__=="__main__":main()
