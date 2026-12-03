"""Prepare explicit public Docker bundle in existing authorized HF Space.
Only source or shell changes cause a Docker rebuild; hourly data do not restart it.
"""
import hashlib
import json
import os
from pathlib import Path
import re
import shutil

source=Path(os.environ["ATLAS_HF_PUBLIC"])
target=Path(os.environ["ATLAS_HF_SPACE"])
root=Path(__file__).resolve().parents[1]
code=("Dockerfile","server.py","atlas_core.py","atlas_futures_v2.py","atlas_futures_costs.py","atlas_futures_backtest_18m.py","atlas_macro_events.py","atlas_coinglass_snapshot.py","iran_data_collector_v2.py","atlas/trading/futures_costs.py")
shell=("index.html","404.html","atlas-dashboard.html","assets","desk","docs","jev")
data=("atlas_state.jev.json","coinglass_snapshot.json")
def checked(base,name):
    p=base/name
    if p.is_symlink() or any(x.is_symlink() for x in p.rglob("*")):raise SystemExit("Unexpected symlink")
    return p
def copy(base,name):
    p=checked(base,name);dest=checked(target,name)
    if p.is_dir():shutil.copytree(p,dest,dirs_exist_ok=True)
    else:
        dest.parent.mkdir(parents=True,exist_ok=True);shutil.copy2(p,dest)
def digest(base,names):
    h=hashlib.sha256()
    for name in names:
        p=checked(base,name)
        for f in ([p] if p.is_file() else sorted(p.rglob("*"))):
            if not f.is_file() or f.name in data:continue
            h.update(str(f.relative_to(base)).encode()+b"\0"+hashlib.sha256(f.read_bytes()).digest())
    return h.hexdigest()
readme=checked(target,"README.md")
content=readme.read_text(encoding="utf-8") if readme.exists() else ""
m=re.match(r"\A---\r?\n(.*?)\r?\n---(?:\r?\n|$)",content,re.S)
meta=m.group(1) if m else "title: ATLAS AI"
sdk=re.search(r"(?m)^sdk:\s*([^\r\n#]+)",meta)
kind=sdk.group(1).strip().strip("'\"") if sdk else None
if kind not in (None,"static","docker"):raise SystemExit("Unsupported existing Space SDK")
if re.search(r"(?m)^app_build_command:",meta):raise SystemExit("Custom Space build command requires review")
fingerprint=hashlib.sha256((digest(root,code)+digest(source,shell)).encode()).hexdigest()
marker=checked(target,"atlas-docker-bundle.json")
if kind=="docker" and marker.exists():
    old=json.loads(marker.read_text())
    if old.get("fingerprint")==fingerprint:
        print("HF_DOCKER_UNCHANGED: engine continues locally; no hourly restart")
        raise SystemExit(0)
for name in code:copy(root,name)
for name in shell+data:copy(source,name)
meta=re.sub(r"(?m)^(sdk|app_file|app_port|sdk_version):[^\r\n]*\r?\n?","",meta).rstrip()
readme.write_text("---\n"+meta+"\nsdk: docker\napp_port: 7860\n---\n"+(content[m.end():] if m else content),encoding="utf-8")
marker.write_text(json.dumps({"fingerprint":fingerprint,"mode":"docker","track_authority":"LOCAL_RESEARCH_FORK"},indent=2)+"\n")
print("HF_DOCKER_BUNDLE_PREPARED")
