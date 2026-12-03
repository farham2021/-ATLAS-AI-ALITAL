"""Scheduled channel or configured signal-group JEV digest; durable pre-send claim prevents retry duplicates."""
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

def resolve_channel(token,env=os.environ,call=telegram_call,log=print):
    """Prefer explicit channel. Otherwise reuse the existing configured signal group.
    Never silently redirect a configured channel, or send to a private chat.
    """
    explicit=env.get("TELEGRAM_CHANNEL_ID","").strip()
    group=env.get("TELEGRAM_GROUP_CHAT_ID","").strip()
    legacy=env.get("TELEGRAM_CHAT_ID","").strip()
    if explicit:
        candidates=[("TELEGRAM_CHANNEL_ID",explicit,{"channel"})]
    elif group:
        candidates=[("TELEGRAM_GROUP_CHAT_ID",group,{"group","supergroup","channel"})]
    elif legacy:
        candidates=[("TELEGRAM_CHAT_ID",legacy,{"channel"})]
    else:raise SystemExit("NOT_CONFIGURED: no configured Telegram destination")
    try:
        bot=call(token,"getMe")
    except Exception:
        raise SystemExit("TOKEN_UNVERIFIED: Telegram getMe failed") from None
    for name,value,types in candidates:
        try:
            chat=call(token,"getChat",{"chat_id":value})
            kind=chat.get("type")
            if kind not in types:
                log(name+": DESTINATION_TYPE_REJECTED")
                continue
            member=call(token,"getChatMember",{"chat_id":chat["id"],"user_id":bot["id"]})
            status=member.get("status")
            if kind=="channel":
                permitted=status=="creator" or (status=="administrator" and member.get("can_post_messages") is True)
            else:
                permitted=status in ("creator","administrator") or (status=="member" and (chat.get("permissions") or {}).get("can_send_messages") is True) or (status=="restricted" and member.get("is_member") is True and member.get("can_send_messages") is True)
            if not permitted:
                log(name+": NO_POST_PERMISSION")
                continue
            log("DESTINATION_ACCESS_VERIFIED: "+kind+" via "+name)
            return str(chat["id"])
        except Exception:
            log(name+": ACCESS_UNVERIFIED")
    raise SystemExit("DESTINATION_UNRESOLVED: no verified configured channel or signal group; no message sent")

def self_test():
    def fake(token,method,params=None):
        if method=="getMe":return {"id":1}
        if method=="getChat":
            x=params["chat_id"]
            return {"id":-100123,"type":"channel"} if x=="@test" else {"id":-100456,"type":"supergroup","permissions":{"can_send_messages":True}} if x=="-100456" else {"id":123,"type":"private"}
        if method=="getChatMember":return {"status":"administrator","can_post_messages":True}
        raise AssertionError(method)
    silent=lambda *a:None
    assert resolve_channel("test",{"TELEGRAM_GROUP_CHAT_ID":"-100456","TELEGRAM_CHAT_ID":"123"},fake,silent)=="-100456"
    assert resolve_channel("test",{"TELEGRAM_CHANNEL_ID":"@test","TELEGRAM_GROUP_CHAT_ID":"-100456"},fake,silent)=="-100123"
    for env in ({"TELEGRAM_CHAT_ID":"123"},{"TELEGRAM_CHANNEL_ID":"-100456","TELEGRAM_GROUP_CHAT_ID":"-100456"},{"TELEGRAM_GROUP_CHAT_ID":"123"}):
        try:resolve_channel("test",env,fake,silent)
        except SystemExit:pass
        else:raise AssertionError("incorrect destination accepted")
    print("OFFLINE_TESTS_PASS: channel priority, configured group fallback, private chat rejection")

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
