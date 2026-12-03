"""Bounded public-only research archives, separate from live JEV and OOS."""
import datetime as dt
import hashlib
import json
import os
from pathlib import Path
import tempfile
import urllib.error

SCHEMA="ATLAS_HISTORY_V1"
UTC=dt.timezone.utc

def error_code(exc):
    return "HTTP_"+str(exc.code) if isinstance(exc,urllib.error.HTTPError) else type(exc).__name__

def archive(kind, series, errors, requested, asof, output):
    if not series:
        status="UNAVAILABLE"
    elif len(series)==requested and not errors and all(x.get("coverage_complete") is True for x in series):
        status="OK"
    else:
        status="PARTIAL"
    body={"schema":SCHEMA,"kind":kind,"generated_at":asof.isoformat(),"status":status,
          "research_only":True,"requested_series":requested,"available_series":len(series),
          "supabase_reads":0,"supabase_writes":0,"series":series,"errors":errors}
    raw=json.dumps(body,sort_keys=True,separators=(",",":"),ensure_ascii=False,allow_nan=False)
    env={"schema":SCHEMA,"sha256":hashlib.sha256(raw.encode()).hexdigest(),"payload":raw}
    path=Path(output);path.parent.mkdir(parents=True,exist_ok=True)
    data=json.dumps(env,separators=(",",":"),ensure_ascii=False).encode()
    if len(data)>4_000_000:raise ValueError("archive size cap exceeded")
    with tempfile.NamedTemporaryFile(dir=path.parent,delete=False) as f:
        tmp=Path(f.name);f.write(data)
    try:os.replace(tmp,path)
    finally:
        if tmp.exists():tmp.unlink()
    print(json.dumps({k:body[k] for k in ("kind","status","requested_series","available_series","supabase_reads","supabase_writes","errors")},ensure_ascii=False))
    return body
