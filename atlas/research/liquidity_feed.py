"""Point-in-time USDⓈ-M market inputs. Candle timestamps denote exclusive close."""
import argparse
import calendar
import concurrent.futures
import csv
import hashlib
import io
import json
import math
import re
import time
import urllib.error
import urllib.parse
import urllib.request
import zipfile
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

VENUE = "BINANCE_USDM"
API = "https://fapi.binance.com"
ARCHIVE = "https://data.binance.vision/data/futures/um/"
INTERVAL = {"1h": 3_600_000, "4h": 14_400_000}


def download(url):
    for attempt in range(3):
        try:
            req = urllib.request.Request(url, headers={"User-Agent": "ATLAS-Market-Research/2"})
            with urllib.request.urlopen(req, timeout=16) as response:
                return response.read()
        except urllib.error.HTTPError as exc:
            if exc.code not in (429, 500, 502, 503, 504) or attempt == 2:
                raise
            delay = exc.headers.get("Retry-After", "")
        except (OSError, TimeoutError):
            if attempt == 2:
                raise
            delay = ""
        time.sleep(min(int(delay), 30) if delay.isdigit() else 2 ** attempt)


def api(path, **params):
    query = urllib.parse.urlencode(params)
    return json.loads(download(API + path + ("?" + query if query else "")))


def num(value):
    if isinstance(value, bool) or value is None or str(value).strip() == "":
        raise ValueError("Missing numeric observation")
    result = float(value)
    if not math.isfinite(result):
        raise ValueError("Non-finite observation")
    return result


def utc(ms):
    return datetime.fromtimestamp(ms / 1000, timezone.utc).isoformat(timespec="milliseconds").replace("+00:00", "Z")


def candle(raw, step):
    opening = int(raw[0])
    if opening % step or int(raw[6]) != opening + step - 1:
        raise ValueError("Unaligned kline")
    return dict(time=utc(opening + step), open=num(raw[1]), high=num(raw[2]), low=num(raw[3]),
                close=num(raw[4]), volume=num(raw[5]), quoteVolume=num(raw[7]), takerBuyVolume=num(raw[9]))


def funding(symbol, start, end):
    out = []
    while start <= end:
        page = api("/fapi/v1/fundingRate", symbol=symbol, startTime=start, endTime=end, limit=1000)
        if not isinstance(page, list):
            raise ValueError("Invalid funding response")
        for r in page:
            t = int(r["fundingTime"])
            if r["symbol"] != symbol or not start <= t <= end:
                raise ValueError("Mismatched funding observation")
            out.append(dict(t=t, rate=num(r["fundingRate"]), mark=num(r["markPrice"])))
        if len(page) < 1000:
            break
        start = max(r["t"] for r in out) + 1
    return out


def live_packet(symbol, tf, now, rates):
    step = INTERVAL[tf]
    close = now // step * step
    bars = api("/fapi/v1/klines", symbol=symbol, interval=tf, endTime=close - 1, limit=72)
    oi = api("/futures/data/openInterestHist", symbol=symbol, period=tf, endTime=close, limit=4)
    if any(r["symbol"] != symbol for r in oi):
        raise ValueError("Mismatched OI instrument")
    return dict(venue=VENUE, symbol=symbol, timeframe=tf, asOf=now,
                candles=[candle(r, step) for r in bars],
                interest=[dict(t=int(r["timestamp"]), value=num(r["sumOpenInterest"])) for r in oi],
                funding=rates)


def archive_file(path, cache):
    local = cache / path
    local.parent.mkdir(parents=True, exist_ok=True)
    check = local.with_suffix(".zip.CHECKSUM")
    if not check.exists():
        check.write_bytes(download(ARCHIVE + path + ".CHECKSUM"))
    expected = check.read_text().split()[0]
    if not re.fullmatch(r"[0-9a-fA-F]{64}", expected):
        raise ValueError("Invalid checksum " + path)
    if not local.exists() or hashlib.sha256(local.read_bytes()).hexdigest() != expected.lower():
        data = download(ARCHIVE + path)
        if hashlib.sha256(data).hexdigest() != expected.lower():
            raise ValueError("Archive checksum mismatch " + path)
        local.write_bytes(data)
    with zipfile.ZipFile(local) as z:
        with z.open(local.stem + ".csv") as f:
            return list(csv.DictReader(io.TextIOWrapper(f, encoding="utf-8-sig")))


def historical(symbol, start, end, tf, cache):
    if not re.fullmatch(r"[A-Z0-9]{2,24}USDT", symbol) or start >= end:
        raise ValueError("Invalid instrument or period")
    step = INTERVAL[tf]
    epoch = lambda day: calendar.timegm(day.timetuple()) * 1000
    lo, hi = epoch(start), epoch(end)
    days = [start + timedelta(days=i) for i in range((end - start).days)]
    bars = []
    for month in sorted({d.strftime("%Y-%m") for d in days}):
        path = f"monthly/klines/{symbol}/{tf}/{symbol}-{tf}-{month}.zip"
        for raw in archive_file(path, cache):
            if lo <= int(raw["open_time"]) < hi:
                cols = ["open_time","open","high","low","close","volume","close_time","quote_volume","count","taker_buy_volume"]
                bars.append(candle([raw[k] for k in cols], step))

    def daily_oi(day):
        name = f"daily/metrics/{symbol}/{symbol}-metrics-{day}.zip"
        rows = []
        for raw in archive_file(name, cache):
            t = int(datetime.fromisoformat(raw["create_time"]).replace(tzinfo=timezone.utc).timestamp() * 1000)
            if raw["symbol"] != symbol:
                raise ValueError("Archive symbol mismatch")
            if t % step == 0 and raw["sum_open_interest"]:
                rows.append(dict(t=t, value=num(raw["sum_open_interest"])))
        return rows

    with concurrent.futures.ThreadPoolExecutor(max_workers=6) as pool:
        interest = sorted((r for daily in pool.map(daily_oi, days) for r in daily), key=lambda r: r["t"])
    rates = funding(symbol, lo - 12*3_600_000, hi)
    return dict(venue=VENUE, symbol=symbol, timeframe=tf, candles=bars, interest=interest, funding=rates)


if __name__ == "__main__":
    p = argparse.ArgumentParser(description="Download checksum-verified historical USDⓈ-M inputs")
    p.add_argument("--symbol", required=True)
    p.add_argument("--start", type=date.fromisoformat, required=True)
    p.add_argument("--end", type=date.fromisoformat, required=True, help="Exclusive UTC date")
    p.add_argument("--timeframe", choices=INTERVAL, default="1h")
    p.add_argument("--cache", type=Path, required=True)
    p.add_argument("--output", type=Path, required=True)
    a = p.parse_args()
    packet = historical(a.symbol, a.start, a.end, a.timeframe, a.cache)
    a.output.write_text(json.dumps(packet, allow_nan=False, separators=(",", ":")) + "\n")
    print(a.symbol, len(packet["candles"]), "closed candles;", len(packet["interest"]), "OI observations;", len(packet["funding"]), "settlements")


def gate(path, **params):
    return json.loads(download("https://api.gateio.ws/api/v4/futures/usdt/"+path+"?"+urllib.parse.urlencode(params)))


def gate_packet(symbol, tf, now, contracts, rates):
    instrument=contracts[symbol]
    contract=instrument["name"]
    multiplier=num(instrument["quanto_multiplier"])
    step=INTERVAL[tf]
    close=now//step*step
    raw=gate("candlesticks",contract=contract,interval=tf,limit=75)
    stats=gate("contract_stats",contract=contract,interval=tf,limit=6)
    # Allow a full interval after the statistics timestamp before using its window.
    snapshots={int(s["time"])*1000+step:s for s in stats}
    bars=[]
    for b in sorted(raw,key=lambda x:int(x["t"])):
        t=int(b["t"])*1000+step
        if t>close:
            continue
        bars.append(dict(time=utc(t),open=num(b["o"]),high=num(b["h"]),low=num(b["l"]),close=num(b["c"]),
                         volume=num(b["v"])*multiplier,quoteVolume=num(b["sum"]),
                         takerBuyVolume=None))
    s=snapshots.get(close,{})
    buy=num(s.get("long_taker_size",0))
    sell=num(s.get("short_taker_size",0))
    return dict(venue="GATE_USDT",symbol=symbol,timeframe=tf,asOf=now,candles=bars[-72:],
                flowFraction=buy/(buy+sell) if buy>=0 and sell>=0 and buy+sell>0 else None,
                flowClose=close,interest=[dict(t=t,value=num(v["open_interest"])*multiplier) for t,v in snapshots.items()],
                funding=rates)
