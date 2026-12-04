"""Synchronize validated public site without changing existing HF Space metadata."""
import os
from pathlib import Path
import re
import shutil
import tempfile
import sys

NAMES=("index.html","404.html","atlas-dashboard.html","atlas_state.jev.json","coinglass_snapshot.json","assets","desk","docs","jev")

def require_static(content):
    m=re.match(r"\A---\r?\n(.*?)\r?\n---(?:\r?\n|$)",content,re.S)
    if not m:raise ValueError("HF README metadata missing; refusing to modify it")
    meta=m.group(1)
    sdk=re.findall(r"(?m)^sdk:[ \t]*([^\r\n#]+)",meta)
    if len(sdk)!=1 or sdk[0].strip().strip("'\"")!="static":
        raise ValueError("HF SDK is not static; refusing to change README or publish")
    if re.search(r"(?m)^app_build_command:",meta):
        raise ValueError("Custom build command requires review")
    app=re.findall(r"(?m)^app_file:[ \t]*([^\r\n#]+)",meta)
    if len(app)!=1 or app[0].strip().strip("'\"") not in ("desk/index.html","index.html","./desk/index.html","./index.html"):
        raise ValueError("Unexpected HF app_file; README preserved")

def checked(base,name):
    p=base/name
    if p.is_symlink() or any(x.is_symlink() for x in p.rglob("*")):raise ValueError("Unexpected symlink")
    return p

def prepare(source,target):
    readme=checked(target,"README.md")
    original=readme.read_bytes()
    require_static(original.decode("utf-8"))
    pairs=[]
    for name in NAMES:
        src=checked(source,name)
        if not src.exists():raise ValueError("Missing public artifact: "+name)
        pairs.append((src,checked(target,name)))
    for src,dest in pairs:
        if src.is_dir():shutil.copytree(src,dest,dirs_exist_ok=True)
        else:shutil.copy2(src,dest)
    if readme.read_bytes()!=original:raise RuntimeError("README changed unexpectedly")
    print("HF_STATIC_BUNDLE_PREPARED: sdk=static; README byte-for-byte unchanged")

def self_test():
    sample=b"---\r\ntitle: ATLAS AI\r\nsdk: static\r\napp_file: desk/index.html\r\n---\r\nDescription\r\n"
    with tempfile.TemporaryDirectory() as d:
        base=Path(d);source=base/"source";target=base/"target"
        source.mkdir();target.mkdir()
        (target/"README.md").write_bytes(sample)
        for name in NAMES:
            p=source/name
            if "." in name:p.write_text("test")
            else:p.mkdir();(p/"fixture.txt").write_text("test")
        (source/"README.md").write_text("sdk: docker")
        prepare(source,target)
        assert (target/"desk/fixture.txt").read_text()=="test"
        assert (target/"README.md").read_bytes()==sample
        (target/"README.md").write_bytes(sample.replace(b"sdk: static",b"sdk: docker"))
        (source/"index.html").write_text("new")
        try:prepare(source,target)
        except ValueError:pass
        else:raise AssertionError("Docker SDK was not rejected")
        assert (target/"index.html").read_text()=="test"
        assert b"sdk: docker" in (target/"README.md").read_bytes()
    print("HF static guard, README preservation and Docker rejection self-test PASS")

if __name__=="__main__":
    if "--self-test" in sys.argv:self_test()
    else:prepare(Path(os.environ["ATLAS_HF_PUBLIC"]),Path(os.environ["ATLAS_HF_SPACE"]))
