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
    diff=subprocess.run(["git","-C",str(root),"diff","--cached","--quiet"])
    if diff.returncode==0:return
    if diff.returncode!=1:raise RuntimeError("Backup checkpoint diff failed")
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
    destinations=list(dict.fromkeys(x.strip() for x in (os.getenv("TELEGRAM_CHAT_ID",""),os.getenv("TELEGRAM_GROUP_CHAT_ID","")) if x.strip()))
    if not destinations or not os.getenv("TELEGRAM_TOKEN"):raise RuntimeError("Telegram backup configuration missing")
    stats={"acknowledged":0,"unknown":0,"rejected":0,"rate_limited":0,"deferred":0}
    for index,destination in enumerate(destinations):
        pending=[]
        for row in rows:
            close=datetime.fromisoformat(row["candle_close"].replace("Z","+00:00")).timestamp()
            if not row["alert"] or not 0<=now-close<3300:continue
            key=hashlib.sha256(json.dumps([destination,row["venue"],row["symbol"],row["timeframe"],close]).encode()).hexdigest()
            prior=state.get(key)
            if prior is None or (prior.get("state")=="retry" and prior.get("retry_at",float("inf"))<=now):
                pending.append((key,row))
            elif prior.get("state")=="retry":stats["deferred"]+=1
        for i in range(0,len(pending),7):
            batch=pending[i:i+7]
            stamp=time.time()
            # Claim durably before sending. Uncertain outcomes are never retried.
            for key,_ in batch:state[key]={"at":stamp,"state":"claimed"}
            checkpoint(root,state)
            result,response,delay=send_telegram(destination,"مسیر پشتیبان ATLAS\n"+message([r for _,r in batch]))
            mid=(response or {}).get("result",{}).get("message_id")
            if result=="sent" and (type(mid) is not int or mid<=0):result="unknown"
            if result not in ("sent","retry","rejected","unknown"):result="unknown"
            for key,_ in batch:
                state[key]["state"]=result
                if result=="retry":state[key]["retry_at"]=stamp+max(10,min(3600,int(delay or 60)))
                if result=="sent":state[key]["message_id"]=mid
            if result=="sent":
                run_id=os.getenv("GITHUB_RUN_ID","")
                for _,r in batch:
                    key="|".join(str(r[k]) for k in ("venue","symbol","timeframe","candle_close"))
                    public[key]={"at":stamp,"acknowledged_at":datetime.fromtimestamp(stamp,__import__("datetime").timezone.utc).isoformat(),"status":"API_ACKNOWLEDGED","run_id":run_id}
                stats["acknowledged"]+=len(batch)
            else:
                stats[{"retry":"rate_limited","unknown":"unknown","rejected":"rejected"}[result]]+=len(batch)
            checkpoint(root,state,public)
            if result=="sent":
                print("Telegram acknowledged",len(batch),"backup warnings; destination slot",index,flush=True)
                time.sleep(1.1)
            else:
                print("::warning::Telegram backup delivery "+result+"; destination slot "+str(index)+"; batch="+str(len(batch)),flush=True)
                # A known rate limit or rejection affects this destination; process others.
                # An uncertain send is kept as unknown and never blindly repeated.
                if result in ("retry","rejected"):
                    stats["deferred"]+=len(pending)-i-len(batch)
                    break
    incomplete=any(stats[k] for k in ("unknown","rejected","rate_limited","deferred"))
    outcome="PARTIAL" if incomplete and stats["acknowledged"] else "UNCONFIRMED" if incomplete else "ACKNOWLEDGED" if stats["acknowledged"] else "NO_NEW_WARNINGS"
    print("BACKUP_DELIVERY_STATUS:",json.dumps({"status":outcome,**stats}),flush=True)
    summary=os.getenv("GITHUB_STEP_SUMMARY")
    if summary:
        with open(summary,"a") as out:out.write("### Backup Telegram delivery\n\n"+outcome+" — "+json.dumps(stats)+"\n")
    # Partial delivery is explicitly degraded; zero confirmed delivery with pending
    # failures remains a failed job rather than masquerading as a successful send.
    if outcome=="UNCONFIRMED":raise RuntimeError("No backup warnings acknowledged in this run; see persisted delivery states")

if __name__=="__main__":
    main()
