"""Synchronize validated public site without changing existing HF Space metadata."""
import os
from pathlib import Path
import re
import shutil
import tempfile
import sys

NAMES=("index.html","404.html","atlas-dashboard.html","atlas_state.jev.json","coinglass_snapshot.json","assets","desk","docs","jev")

def require_static(content,repair=False):
    m=re.match(r"\A---\r?\n(.*?)\r?\n---(?:\r?\n|$)",content,re.S)
    if not m:raise ValueError("HF README metadata missing; refusing to modify it")
    meta=m.group(1)
    sdk=re.findall(r"(?m)^sdk:[ \t]*([^\r\n#]+)",meta)
    if len(sdk)!=1 or sdk[0].strip().strip("'\"")!="static":
        raise ValueError("HF SDK is not static; refusing to change README or publish")
    if re.search(r"(?m)^app_build_command:",meta):
        raise ValueError("Custom build command requires review")
    app=re.findall(r"(?m)^app_file:[ \t]*([^\r\n#]+)",meta)
    if not (repair and not app) and (len(app)!=1 or app[0].strip().strip("'\"") not in ("desk/index.html","index.html","./desk/index.html","./index.html")):
        raise ValueError("Unexpected HF app_file; README preserved")

def checked(base,name):
    p=base/name
    if p.is_symlink() or any(x.is_symlink() for x in p.rglob("*")):raise ValueError("Unexpected symlink")
    return p

def repair_entrypoint(content):
    """Explicit one-time repair, never part of scheduled synchronization."""
    require_static(content,repair=True)
    m=re.match(r"\A---\r?\n(.*?)\r?\n---(?:\r?\n|$)",content,re.S)
    meta=re.sub(r"(?m)^(app_file|app_port):[^\r\n]*\r?\n?","",m.group(1)).rstrip()
    return "---\n"+meta+"\napp_file: index.html\n---\n"+content[m.end():]

def prepare(source,target,repair=False):
    readme=checked(target,"README.md")
    original=readme.read_bytes()
    text=original.decode("utf-8")
    require_static(text,repair=True)
    # The static entrypoint is a deployment contract. Repair only if it drifts;
    # normal syncs preserve the exact bytes, including formatting and description.
    meta=re.match(r"\A---\r?\n(.*?)\r?\n---(?:\r?\n|$)",text,re.S).group(1)
    app=re.findall(r"(?m)^app_file:[ \t]*([^\r\n#]+)",meta)
    drift=not app or app[0].strip().strip("'\"")!="index.html" or bool(re.search(r"(?m)^app_port:",meta))
    repair=repair or drift
    expected=repair_entrypoint(text).encode("utf-8") if drift else original
    pairs=[]
    for name in NAMES:
        src=checked(source,name)
        if not src.exists():raise ValueError("Missing public artifact: "+name)
        pairs.append((src,checked(target,name)))
    for src,dest in pairs:
        if src.is_dir():shutil.copytree(src,dest,dirs_exist_ok=True)
        else:shutil.copy2(src,dest)
    # HF-specific root shell: no redirect to a potentially unsupported subdirectory.
    # Retain /desk and /docs for clients that already use those URLs.
    for src in sorted((source/"desk").iterdir()):
        if not src.is_file() or src.name.startswith(".") or src.name in ("atlas_state.jev.json","coinglass_snapshot.json"):continue
        if src.suffix not in (".html",".js",".css",".mjs",".webmanifest",".svg",".png",".ico"):continue
        if src.name in NAMES and src.name!="index.html":continue
        dest=checked(target,src.name)
        if src.suffix==".html":
            dest.write_text(src.read_text(encoding="utf-8").replace("../assets/","./assets/"),encoding="utf-8")
        else:shutil.copy2(src,dest)
    if expected!=original:readme.write_bytes(expected)
    if readme.read_bytes()!=expected:raise RuntimeError("README changed unexpectedly")
    print("HF_STATIC_BUNDLE_PREPARED: sdk=static; root dashboard and desk aliases")
    print("HF_README_REPAIR_APPLIED" if expected!=original else "HF_README_BYTE_IDENTICAL")

def self_test():
    sample=b"---\r\ntitle: ATLAS AI\r\nsdk: static\r\napp_file: index.html\r\n---\r\nDescription\r\n"
    with tempfile.TemporaryDirectory() as d:
        base=Path(d);source=base/"source";target=base/"target"
        source.mkdir();target.mkdir()
        (target/"README.md").write_bytes(sample)
        for name in NAMES:
            p=source/name
            if "." in name:p.write_text("test")
            else:p.mkdir();(p/"fixture.txt").write_text("test")
        (source/"README.md").write_text("sdk: docker")
        (source/"desk/index.html").write_text('<script src="../assets/atlas-ui.js"></script>')
        prepare(source,target)
        assert (target/"desk/fixture.txt").read_text()=="test"
        assert (target/"README.md").read_bytes()==sample
        assert (target/"index.html").read_text()=='<script src="./assets/atlas-ui.js"></script>'
        assert "app_file: index.html" in repair_entrypoint(sample.decode())
        assert "app_port:" not in repair_entrypoint(sample.decode().replace("sdk: static","sdk: static\r\napp_port: 7860"))
        legacy=sample.replace(b"app_file: index.html",b"app_file: desk/index.html\r\napp_port: 7860")
        (target/"README.md").write_bytes(legacy)
        prepare(source,target)
        fixed=(target/"README.md").read_bytes()
        assert b"app_file: index.html" in fixed and b"app_port:" not in fixed
        prepare(source,target)
        assert (target/"README.md").read_bytes()==fixed
        (target/"README.md").write_bytes(sample.replace(b"sdk: static",b"sdk: docker"))
        (source/"index.html").write_text("new")
        try:prepare(source,target)
        except ValueError:pass
        else:raise AssertionError("Docker SDK was not rejected")
        assert (target/"index.html").read_text()=='<script src="./assets/atlas-ui.js"></script>'
        assert b"sdk: docker" in (target/"README.md").read_bytes()
    print("HF static guard, README preservation and Docker rejection self-test PASS")

if __name__=="__main__":
    if "--self-test" in sys.argv:self_test()
    else:prepare(Path(os.environ["ATLAS_HF_PUBLIC"]),Path(os.environ["ATLAS_HF_SPACE"]),repair=os.environ.get("HF_REPAIR_ENTRYPOINT")=="true")
