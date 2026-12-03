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

def resolve_channel(token,env=os.environ,call=telegram_call):
    """Reuse existing configured aliases, only if they identify one verified channel."""
    explicit=env.get("TELEGRAM_CHANNEL_ID","").strip()
    names=("TELEGRAM_CHANNEL_ID",) if explicit else ("TELEGRAM_GROUP_CHAT_ID","TELEGRAM_CHAT_ID")
    candidates=[(name,env.get(name,"").strip()) for name in names if env.get(name,"").strip()]
    if not candidates:raise SystemExit("NOT_CONFIGURED: no configured Telegram destination aliases")
    try:
        bot=call(token,"getMe")
    except Exception:
        raise SystemExit("TOKEN_UNVERIFIED: Telegram getMe failed") from None
    verified={}
    uncertain=False
    for name,value in candidates:
        try:
            chat=call(token,"getChat",{"chat_id":value})
            if chat.get("type")!="channel":
                print(name+": NOT_A_CHANNEL")
                continue
            member=call(token,"getChatMember",{"chat_id":chat["id"],"user_id":bot["id"]})
            if not (member.get("status")=="creator" or (member.get("status")=="administrator" and member.get("can_post_messages") is True)):
                print(name+": NO_POST_PERMISSION")
                continue
            verified[str(chat["id"])]=name
        except Exception:
            uncertain=True
            print(name+": ACCESS_UNVERIFIED")
    if len(verified)!=1 or uncertain:
        raise SystemExit("CHANNEL_UNRESOLVED: need exactly one verified configured channel; no message sent")
    channel,name=next(iter(verified.items()))
    print("CHANNEL_ACCESS_VERIFIED via "+name)
    return channel

def self_test():
    def fake(token,method,params=None):
        if method=="getMe":return {"id":1}
        if method=="getChat":
            return {"id":-100123 if params["chat_id"] in ("@test","-100123") else -100456,"type":"channel" if params["chat_id"] in ("@test","-100123") else "supergroup"}
        if method=="getChatMember":return {"status":"administrator","can_post_messages":True}
        raise AssertionError(method)
    assert resolve_channel("test",{"TELEGRAM_GROUP_CHAT_ID":"@test","TELEGRAM_CHAT_ID":"-100123"},fake)=="-100123"
    assert resolve_channel("test",{"TELEGRAM_CHANNEL_ID":"@test","TELEGRAM_GROUP_CHAT_ID":"-100456"},fake)=="-100123"
    try:resolve_channel("test",{"TELEGRAM_GROUP_CHAT_ID":"-100456"},fake)
    except SystemExit:pass
    else:raise AssertionError("group incorrectly accepted as channel")
    print("Telegram channel resolution tests passed")

def main():
    import sys
    if "--self-test" in sys.argv:self_test();return
    token=os.getenv("TELEGRAM_TOKEN","").strip()
    if not token:raise SystemExit("NOT_CONFIGURED: token missing")
    channel=resolve_channel(token)
    if "--check-channel" in sys.argv:return
    state=validate_snapshot(Path("atlas_state.jev.json").read_bytes())
    brief=state.get("persian_brief")
    if not brief:raise SystemExit("No verified Persian brief")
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
