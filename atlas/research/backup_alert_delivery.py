"""Deliver paper warnings from a published backup feed while Supabase is restricted."""
import hashlib
import json
import os
from pathlib import Path
import subprocess
import time
from datetime import datetime
from atlas.research.liquidity_worker import message, send_telegram

def git(root, *args):
    subprocess.run(["git","-C",str(root),*args],check=True)

def checkpoint(root, state, public=None):
    (root/"delivery.json").write_text(json.dumps(state,sort_keys=True,separators=(",",":")))
    git(root,"add","delivery.json")
    if public is not None:
        (root/"public-receipts.json").write_text(json.dumps(public,sort_keys=True,separators=(",",":")))
        git(root,"add","public-receipts.json")
    git(root,"-c","user.name=ATLAS","-c","user.email=github-actions[bot]@users.noreply.github.com",
        "commit","-m","Checkpoint backup alert delivery")
    git(root,"push","origin","HEAD:refs/heads/atlas-market-feed")

def main():
    root=Path(os.environ["GITHUB_WORKSPACE"])
    rows=json.loads((root/"latest.json").read_text())
    path=root/"delivery.json"
    previous=json.loads(path.read_text()) if path.exists() else {}
    now=time.time()
    public_path=root/"public-receipts.json"
    public_raw=json.loads(public_path.read_text()) if public_path.exists() else {}
    public={k:v for k,v in public_raw.items() if isinstance(v,dict) and isinstance(v.get("at"),(int,float)) and v["at"]>=now-86400}
    state={k:v for k,v in previous.items() if v["at"]>=now-86400}
    destinations=set(filter(None,[os.getenv("TELEGRAM_CHAT_ID"),os.getenv("TELEGRAM_GROUP_CHAT_ID")]))
    if not destinations: raise RuntimeError("No configured destination")
    for destination in destinations:
        pending=[]
        for row in rows:
            close=datetime.fromisoformat(row["candle_close"].replace("Z","+00:00")).timestamp()
            if not row["alert"] or not 0<=now-close<3300: continue
            key=hashlib.sha256(json.dumps([destination,row["venue"],row["symbol"],row["timeframe"],close]).encode()).hexdigest()
            if key not in state: pending.append((key,row))
        for i in range(0,len(pending),7):
            batch=pending[i:i+7]
            for key,_ in batch: state[key]={"at":now,"state":"claimed"}
            checkpoint(root,state)
            result,response,delay=send_telegram(destination,"مسیر پشتیبان ATLAS\n"+message([r for _,r in batch]))
            for key,_ in batch:
                if result=="retry": del state[key]
                else: state[key]["state"]=result
            if result=="sent":
                stamp=time.time();run_id=os.getenv("GITHUB_RUN_ID","")
                for _,r in batch:
                    key="|".join(str(r[k]) for k in ("venue","symbol","timeframe","candle_close"))
                    public[key]={"at":stamp,"acknowledged_at":datetime.fromtimestamp(stamp, __import__("datetime").timezone.utc).isoformat(),"status":"API_ACKNOWLEDGED","run_id":run_id}
            checkpoint(root,state,public)
            if result!="sent": raise RuntimeError("Telegram backup delivery "+result)
            print("Telegram acknowledged",len(batch),"backup warnings")
            time.sleep(1.1)

if __name__=="__main__":
    main()
