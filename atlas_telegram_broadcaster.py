"""Channel-only scheduled JEV digest; durable pre-send claim prevents retry duplicates."""
import hashlib
import json
import os
import subprocess
import urllib.parse
import urllib.request
from pathlib import Path
from atlas_core import validate_snapshot, utc_now

def git(root,*args):
    return subprocess.run(["git","-C",str(root),*args],check=True,capture_output=True,text=True).stdout.strip()

def record(root,key,data):
    p=root/(key+".json")
    p.write_text(json.dumps(data,ensure_ascii=False),encoding="utf-8")
    git(root,"add",p.name)
    git(root,"commit","-m","Channel digest "+data["status"]+" "+key[:12])
    git(root,"push","origin","HEAD:refs/heads/atlas-channel-ledger")

def telegram_call(token,method,params=None):
    try:
        req=urllib.request.Request("https://api.telegram.org/bot"+token+"/"+method,data=urllib.parse.urlencode(params or {}).encode())
        with urllib.request.urlopen(req,timeout=20) as res:result=json.loads(res.read(100000))
        if result.get("ok") is not True:raise ValueError("Telegram API rejected request")
        return result["result"]
    except Exception:
        raise RuntimeError("Telegram "+method+" failed; no credentials printed") from None

def verify_channel(token,channel):
    try:
        bot=telegram_call(token,"getMe")
        chat=telegram_call(token,"getChat",{"chat_id":channel})
        if chat.get("type")!="channel":raise ValueError("destination is not a channel")
        member=telegram_call(token,"getChatMember",{"chat_id":chat["id"],"user_id":bot["id"]})
        if not (member.get("status")=="creator" or (member.get("status")=="administrator" and member.get("can_post_messages") is True)):
            raise ValueError("bot lacks channel posting permission")
        print("CHANNEL_ACCESS_VERIFIED: bot can post")
        return str(chat["id"])
    except Exception:
        raise SystemExit("CHANNEL_ACCESS_UNVERIFIED: check existing channel secret and bot admin posting permission") from None

def main():
    token=os.getenv("TELEGRAM_TOKEN","").strip()
    channel=os.getenv("TELEGRAM_CHANNEL_ID","").strip()
    if not token or not channel:
        print("NOT_CONFIGURED: explicit channel credentials missing");return
    if not (channel.startswith("@") or channel.startswith("-100")):raise SystemExit("Channel ID must be explicit")
    state=validate_snapshot(Path("atlas_state.jev.json").read_bytes())
    brief=state.get("persian_brief")
    if not brief:raise SystemExit("No verified Persian brief")
    channel=verify_channel(token,channel)
    root=Path(os.environ["ATLAS_CHANNEL_LEDGER"])
    stamp=utc_now();cycle=stamp.strftime("%Y-%m-%d")+"T"+str(stamp.hour//4*4).zfill(2)
    dest=hashlib.sha256(channel.encode()).hexdigest()
    key=hashlib.sha256((channel+"|"+cycle).encode()).hexdigest()
    if (root/(key+".json")).exists():
        print("SKIPPED: cycle already claimed");return
    body="\n\n".join(str(brief.get(k,"")) for k in ("headline","crypto_text","iran_text","track_text"))
    content_hash=hashlib.sha256(body.encode()).hexdigest()
    previous=[json.loads(p.read_text()) for p in root.glob("*.json")]
    latest=max((r for r in previous if r.get("destination_hash")==dest),key=lambda r:r["cycle"],default=None)
    if latest and latest.get("content_hash")==content_hash:
        print("SKIPPED: unchanged content already claimed");return
    receipt={"status":"PENDING","cycle":cycle,"snapshot_at":state["ts_utc"],"content_hash":content_hash,"destination_hash":dest}
    record(root,key,receipt)
    msg="گزارش پژوهشی ATLAS AI\n"+state["ts_utc"]+"\n\n"+body+"\n\nhttps://farham2021.github.io/atlas-terminal/desk/\nمعاملات آزمایشی؛ نه توصیه سرمایه‌گذاری."
    try:
        req=urllib.request.Request("https://api.telegram.org/bot"+token+"/sendMessage",data=urllib.parse.urlencode({"chat_id":channel,"text":msg[:3900],"disable_web_page_preview":"true"}).encode())
        with urllib.request.urlopen(req,timeout=20) as res:result=json.loads(res.read(100000))
        mid=result.get("result",{}).get("message_id")
        if result.get("ok") is not True or type(mid) is not int:raise ValueError("No API acknowledgement")
    except Exception:
        receipt.update(status="UNCONFIRMED")
        record(root,key,receipt)
        raise SystemExit("Telegram acknowledgement unavailable; no automatic retry")
    receipt.update(status="DELIVERED",message_id=mid,acknowledged_at=utc_now().isoformat())
    record(root,key,receipt)
    print("DELIVERED: Telegram API acknowledged message_id="+str(mid))

if __name__=="__main__":main()
