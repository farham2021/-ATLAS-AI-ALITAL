"""Collect same-contract research, persist it by closed bar, deliver claimed warnings."""
import argparse
import concurrent.futures
import hashlib
import json
import logging
import os
import subprocess
import time
import urllib.error
import urllib.parse
import urllib.request
import uuid
from collections import Counter
from pathlib import Path

from atlas.delivery.telegram_receipts import build_telegram_receipt, persist_telegram_receipt
from atlas.markets.top100_universe import discover_top100
from atlas.research.liquidity_feed import INTERVAL, api, funding, live_packet, utc, gate, gate_packet, num
from atlas_desk import personal_universe

ROOT = Path(__file__).resolve().parents[2]
TRIGGERS = {
    "bear_trap":"جاروب کف و بازگشت قیمت", "bull_trap":"جاروب سقف و بازگشت قیمت",
    "resistance_pressure":"فشار خرید نزدیک مقاومت", "support_pressure":"فشار فروش نزدیک حمایت",
    "breakout":"بسته‌شدن بالای مقاومت", "breakdown":"بسته‌شدن زیر حمایت",
    "ifvg_inversion":"شکسته‌شدن محدودهٔ FVG", "ifvg_retest":"آزمون دوبارهٔ iFVG",
}


def database(path, payload=None, method="POST"):
    base = os.environ["SUPABASE_URL"].rstrip("/")
    key = os.environ["SUPABASE_SERVICE_ROLE_KEY"]
    req = urllib.request.Request(base+"/rest/v1/"+path, method=method,
        headers={"apikey":key,"Authorization":"Bearer "+key,"Content-Type":"application/json"},
        data=None if payload is None else json.dumps(payload, allow_nan=False).encode())
    with urllib.request.urlopen(req, timeout=18) as response:
        body = response.read()
        return json.loads(body) if body else None


def instruments(requested):
    gate_contracts={}
    try:
        catalog=api("/fapi/v1/exchangeInfo")["symbols"]
    except urllib.error.HTTPError as exc:
        if exc.code not in (403,451,503):
            raise
        gate_contracts={s["name"].replace("_",""):s for s in gate("contracts")
                        if s["name"].endswith("_USDT") and s["type"]=="direct" and not s["in_delisting"]}
        if not gate_contracts:
            raise RuntimeError("Gate perpetual catalog unavailable")
        catalog=[]
    contracts = {s["baseAsset"]:s["symbol"] for s in catalog
                 if s["status"]=="TRADING" and s["contractType"]=="PERPETUAL" and s["quoteAsset"]=="USDT"}
    contracts.update({s.removesuffix("USDT"):s for s in gate_contracts})
    if requested:
        invalid = set(requested)-set(contracts.values())
        if invalid:
            raise ValueError("Unavailable USDT perpetual: "+",".join(sorted(invalid)))
        return list(dict.fromkeys(requested)),gate_contracts
    bases = list(personal_universe())
    try:
        bases += [x["symbol"].removesuffix("USDT") for x in discover_top100(include_beyond=False)]
    except (OSError, ValueError) as exc:
        logging.warning("CoinGecko universe unavailable (%s); using ATLAS cached symbols and personal list",type(exc).__name__)
        cached = database("atlas_ohlcv_closed_cache?select=symbol&timeframe=eq.4h&limit=200",method="GET")
        bases += [x["symbol"] for x in cached]
    # Some native contracts are quoted per 1000 tokens. Keep the actual exchange symbol and units.
    return list(dict.fromkeys(contracts[b] if b in contracts else contracts["1000"+b]
                              for b in bases if b in contracts or "1000"+b in contracts)),gate_contracts


def scan(symbols, now, complete=(), gate_contracts=None):
    def collect(sym):
        needed=[tf for tf,step in INTERVAL.items() if (sym,tf,now//step*step) not in complete]
        if not needed:
            return [],[]
        packets,errors = [],[]
        try:
            if gate_contracts:
                raw=gate("funding_rate",contract=gate_contracts[sym]["name"],limit=12)
                rates=[dict(t=int(v["t"])*1000,rate=num(v["r"]),mark=None) for v in raw]
            else:
                rates = funding(sym,now-24*3_600_000,now)
        except (OSError,ValueError,KeyError) as exc:
            errors.append((sym,"funding",type(exc).__name__))
            rates = []
        for tf in needed:
            try:
                packets.append(gate_packet(sym,tf,now,gate_contracts,rates) if gate_contracts else live_packet(sym,tf,now,rates))
            except (OSError,ValueError,KeyError) as exc:
                errors.append((sym,tf,type(exc).__name__))
        return packets,errors

    records,failures = [],[]
    with concurrent.futures.ThreadPoolExecutor(max_workers=4) as pool:
        for packets,errors in pool.map(collect,symbols):
            failures.extend(errors)
            if not packets:
                continue
            # Isolate a malformed contract from all other instruments in the cycle.
            proc = subprocess.run(["node",str(ROOT/"research"/"atlas-liquidity.cjs")],
                input=json.dumps(packets,allow_nan=False),text=True,capture_output=True,timeout=20)
            if proc.returncode:
                failures.append((packets[0]["symbol"],"engine","invalid_input"))
                continue
            for row in json.loads(proc.stdout):
                if row["candle_close"]:
                    records.append(row)
                else:
                    failures.append((row["symbol"],row["timeframe"],row["details"]["reason"]))
    return records,failures


def message(rows):
    lines=["هشدار پژوهشی ATLAS | قرارداد دائمی"]
    for row in rows:
        d=row["details"]
        up=row["direction"]=="LONG"
        side="احتمال رشد" if up else "خطر ریزش"
        action="تثبیت بالای سطح را پیگیری کن" if up else "ریسک افت را تا بازپس‌گیری سطح بررسی کن"
        trigger=TRIGGERS[d["event"]]
        lines.extend([f'\n{row["venue"]} · {row["symbol"]} · {row["timeframe"]} · {side} · {"فوریت بالا" if d["urgency"]=="high" else "زیر نظر"}',
                      f'{trigger} در {d["trigger_level"]:.7g} | امتیاز {row["quant_score"]}/۱۰۰',
                      f'{action} | ابطال سناریو {d["invalidation"]:.7g}',
                      f'بسته‌شدن کندل {row["candle_close"][:16].replace("T"," ")} UTC'])
    return "\n".join(lines)


def send_telegram(chat_id, text):
    req=urllib.request.Request("https://api.telegram.org/bot"+os.environ["TELEGRAM_TOKEN"]+"/sendMessage",
        data=json.dumps({"chat_id":chat_id,"text":text}).encode(),headers={"Content-Type":"application/json"},method="POST")
    try:
        with urllib.request.urlopen(req,timeout=15) as response:
            data=json.load(response)
    except urllib.error.HTTPError as exc:
        try:
            data=json.loads(exc.read())
        except (ValueError,UnicodeError):
            data={}
        print("TELEGRAM_TRANSPORT_HTTP:",exc.code,flush=True)
        if exc.code==429:
            try:delay=int(data.get("parameters",{}).get("retry_after",60))
            except (TypeError,ValueError,AttributeError):delay=60
            return "retry",None,min(3600,max(10,delay))
        return ("rejected" if 400<=exc.code<500 else "unknown"),None,None
    except (OSError,ValueError) as exc:
        print("TELEGRAM_TRANSPORT_UNCERTAIN:",type(exc).__name__,flush=True)
        return "unknown",None,None
    mid=data.get("result",{}).get("message_id") if isinstance(data,dict) and isinstance(data.get("result"),dict) else None
    if not isinstance(data,dict) or data.get("ok") is not True or type(mid) is not int or mid<=0:
        print("TELEGRAM_TRANSPORT_UNCERTAIN: missing valid API receipt",flush=True)
        return "unknown",None,None
    return "sent",data,None


def deliver():
    private=os.getenv("TELEGRAM_CHAT_ID","").strip()
    group=os.getenv("TELEGRAM_GROUP_CHAT_ID","").strip()
    if not (private or group) or not os.getenv("TELEGRAM_TOKEN"):
        raise RuntimeError("Telegram delivery configuration missing")
    for dest in dict.fromkeys(filter(None,(private,group))):
        dest_hash=hashlib.sha256(dest.encode()).hexdigest()
        for _ in range(30):
            token=str(uuid.uuid4())
            rows=database("rpc/atlas_claim_liquidity",{"p_destination":dest_hash,"p_token":token})
            if not rows:
                break
            state,response,delay=send_telegram(dest,message(rows))
            stamp=int(time.time()*1000)
            change={"state":state,"updated_at":utc(stamp)}
            receipt=None
            if response:
                receipt=build_telegram_receipt(dest,response,"sendMessage",os.getenv("GITHUB_RUN_ID"),
                    "LIQUIDITY",token,private,group)
                if not receipt:
                    change["state"]=state="unknown"
                else:
                    change["message_id"]=receipt["message_id"]
            if delay:
                change["retry_at"]=utc(stamp+delay*1000)
            database("atlas_liquidity_deliveries?claim_token=eq."+token+"&state=eq.sending",change,"PATCH")
            if receipt:
                persist_telegram_receipt(receipt)
            if state!="sent":
                raise RuntimeError("Telegram delivery "+state)
            time.sleep(1.1)


def main():
    p=argparse.ArgumentParser()
    p.add_argument("--symbols", help="Comma-separated native perpetual contracts")
    p.add_argument("--preview",action="store_true",help="Print observations without writing or delivering")
    p.add_argument("--store-only",action="store_true")
    args=p.parse_args()
    now=int(time.time()*1000)
    wanted=args.symbols.split(",") if args.symbols else None
    symbols,gate_contracts=instruments(wanted)
    if not symbols:
        raise RuntimeError("No eligible contracts")
    complete=set()
    if not args.preview:
        for tf,step in INTERVAL.items():
            close=now//step*step
            query=urllib.parse.urlencode({"select":"symbol","venue":"eq.GATE_USDT" if gate_contracts else "eq.BINANCE_USDM","model_version":"eq.liquidity-quant-v1",
                    "timeframe":"eq."+tf,"status":"neq.unavailable","candle_close":"eq."+utc(close)})
            complete.update((r["symbol"],tf,close) for r in database("atlas_liquidity_signals?"+query,method="GET"))
    records,failures=scan(symbols,now,complete,gate_contracts)
    if args.preview:
        print(json.dumps(records,allow_nan=False))
    else:
        saved=sum(database("rpc/atlas_save_liquidity",{"p_rows":records[i:i+50]}) for i in range(0,len(records),50))
        print(json.dumps(dict(contracts=len(symbols),computed=len(records),saved=saved,
                              outcomes=dict(Counter(r["status"] for r in records)),failures=failures[:20])))
        if not args.store_only:
            deliver()
    if not any(r["quant_score"] is not None for r in records) and not complete:
        raise RuntimeError("No complete closed-bar Quant Score")


if __name__=="__main__":
    main()
