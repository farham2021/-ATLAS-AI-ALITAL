"""ATLAS Docker research mirror. Serve only public files, not repository or secrets."""
import datetime as dt
import http.server
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import threading
import time
import urllib.parse
import urllib.request
from functools import partial
from atlas_core import validate_snapshot, load_previous_track, encode, utc_now

ROOT=Path(__file__).resolve().parent
PUBLIC=Path(os.environ.get("ATLAS_PUBLIC_DIR",str(ROOT/"public"))).resolve()
DATA=Path(os.environ.get("ATLAS_RUNTIME_DIR",str(ROOT/"runtime"))).resolve()
INTERVAL=900
CANONICAL="https://farham2021.github.io/atlas-terminal/atlas_state.jev.json"
SNAPSHOT="atlas_state.jev.json"
STATE_PATHS={"/"+SNAPSHOT,"/desk/"+SNAPSHOT,"/docs/"+SNAPSHOT,"/jev/"+SNAPSHOT}
STATUS={"last_attempt":None,"last_success":None,"last_error":None}

def atomic(path,raw):
    path.parent.mkdir(parents=True,exist_ok=True)
    with tempfile.NamedTemporaryFile(dir=path.parent,delete=False) as f:
        f.write(raw);name=f.name
    os.replace(name,path)

def valid_track(path):
    try:return load_previous_track(path) is not None
    except Exception:return False

def seed():
    dest=DATA/SNAPSHOT
    if valid_track(dest):return
    # Prefer the last canonical published ledger over a bundled seed; never invent zero history.
    try:
        req=urllib.request.Request(CANONICAL,headers={"Cache-Control":"no-cache","User-Agent":"ATLAS-Docker/1"})
        with urllib.request.urlopen(req,timeout=15) as res:raw=res.read(2_000_001)
        candidate=DATA/"canonical-seed.json";atomic(candidate,raw)
        if not valid_track(candidate):raise ValueError("invalid canonical ledger")
        atomic(dest,raw);return
    except Exception:pass
    if valid_track(PUBLIC/SNAPSHOT):atomic(dest,(PUBLIC/SNAPSHOT).read_bytes())
    else:raise RuntimeError("no verified seed ledger")

def cycle():
    STATUS["last_attempt"]=utc_now().isoformat()
    seed()
    current=DATA/SNAPSHOT
    with tempfile.TemporaryDirectory(dir=DATA) as d:
        candidate=Path(d)/SNAPSHOT
        # The local Docker history is a separate paper research record, not the
        # canonical GitHub/Telegram ledger. No Telegram sends from this mirror.
        subprocess.run([sys.executable,str(ROOT/"atlas_core.py"),"--output",str(candidate),"--previous-state",str(current)],cwd=ROOT,check=True,timeout=1800)
        state=validate_snapshot(candidate.read_bytes())
        if not valid_track(candidate):raise ValueError("missing track ledger")
        state["runtime"]={"engine":"HF_DOCKER","track_authority":"LOCAL_RESEARCH_FORK","storage":"LOCAL_VOLUME_IF_CONFIGURED","telegram":"CANONICAL_GITHUB_ONLY"}
        if state.get("track_record"):
            state["track_record"]["authority"]="LOCAL_RESEARCH_FORK"
        payload=json.dumps(encode(state),ensure_ascii=False,allow_nan=False,separators=(",",":")).encode()
        validate_snapshot(payload)
        atomic(current,payload)
        STATUS["last_success"]=utc_now().isoformat()
        STATUS["last_error"]=None
        print("ATLAS_CYCLE_OK",state["ts_utc"],flush=True)
        try:
            target=Path(d)/"coinglass_snapshot.json"
            subprocess.run([sys.executable,str(ROOT/"atlas_coinglass_snapshot.py"),str(target)],cwd=ROOT,check=True,timeout=120)
            if target.is_file():atomic(DATA/target.name,target.read_bytes())
        except Exception as exc:print("COINGLASS_UNAVAILABLE",type(exc).__name__,flush=True)

def background_engine_loop():
    while True:
        start=time.monotonic()
        try:cycle()
        except Exception as exc:
            STATUS["last_error"]=type(exc).__name__
            print("ATLAS_CYCLE_FAILED",type(exc).__name__,flush=True)
        time.sleep(max(15,INTERVAL-(time.monotonic()-start)))

class Handler(http.server.SimpleHTTPRequestHandler):
    def end_headers(self):
        self.send_header("Cache-Control","no-store, must-revalidate")
        self.send_header("X-Content-Type-Options","nosniff")
        super().end_headers()
    def translate_path(self,path):
        clean=urllib.parse.unquote(urllib.parse.urlsplit(path).path)
        if clean in STATE_PATHS:return str(DATA/SNAPSHOT)
        if clean in ("/coinglass_snapshot.json","/desk/coinglass_snapshot.json","/docs/coinglass_snapshot.json"):
            return str(DATA/"coinglass_snapshot.json") if (DATA/"coinglass_snapshot.json").exists() else str(PUBLIC/"coinglass_snapshot.json")
        p=Path(super().translate_path(path)).resolve()
        return str(p if p.is_relative_to(PUBLIC) else PUBLIC/".not-found")
    def list_directory(self,path):
        self.send_error(404);return None
    def health(self,head=False):
        result=dict(STATUS)
        try:
            data=validate_snapshot((DATA/SNAPSHOT).read_bytes())
            age=(utc_now()-dt.datetime.fromisoformat(data["ts_utc"].replace("Z","+00:00"))).total_seconds()
            result.update(status="OK" if age<=4500 else "DEGRADED",age_seconds=round(age),snapshot_at=data["ts_utc"],snapshot_status=data["status"])
            code=200 if age<=4500 else 503
        except Exception as exc:
            code=503;result.update(status="UNAVAILABLE",reason=type(exc).__name__)
        raw=json.dumps(result).encode()
        self.send_response(code);self.send_header("Content-Type","application/json");self.send_header("Content-Length",str(len(raw)));self.end_headers()
        if not head:self.wfile.write(raw)
    def do_GET(self):
        if urllib.parse.urlsplit(self.path).path=="/healthz":return self.health()
        return super().do_GET()
    def do_HEAD(self):
        if urllib.parse.urlsplit(self.path).path=="/healthz":return self.health(True)
        return super().do_HEAD()

def self_test():
    assert STATE_PATHS=={"/atlas_state.jev.json","/desk/atlas_state.jev.json","/docs/atlas_state.jev.json","/jev/atlas_state.jev.json"}
    with tempfile.TemporaryDirectory() as d:
        p=Path(d)/"x";atomic(p,b"one");atomic(p,b"two");assert p.read_bytes()==b"two"
    print("Docker runtime smoke: atomic publication and alias contract PASS")

if __name__=="__main__":
    if "--self-test" in sys.argv:self_test();sys.exit(0)
    DATA.mkdir(parents=True,exist_ok=True)
    threading.Thread(target=background_engine_loop,daemon=True,name="atlas-engine").start()
    with http.server.ThreadingHTTPServer(("0.0.0.0",int(os.environ.get("PORT","7860"))),partial(Handler,directory=str(PUBLIC))) as httpd:
        print("ATLAS Docker listening",httpd.server_port,flush=True)
        httpd.serve_forever()
