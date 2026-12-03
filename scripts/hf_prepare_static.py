"""Synchronize the validated public site and normalize HF Static Space metadata."""
import os
from pathlib import Path
import re
import shutil
import tempfile
import sys

NAMES=("index.html","404.html","atlas-dashboard.html","atlas_state.jev.json","coinglass_snapshot.json","assets","desk","docs","jev")
def static_readme(content):
    m=re.match(r"\A---\r?\n(.*?)\r?\n---(?:\r?\n|$)",content,re.S)
    meta=m.group(1) if m else "title: ATLAS AI"
    sdk=re.search(r"(?m)^sdk:\s*([^\r\n#]+)",meta)
    kind=sdk.group(1).strip().strip("'\"") if sdk else None
    if kind not in (None,"static","docker"):raise ValueError("Unexpected Space SDK")
    if re.search(r"(?m)^app_build_command:",meta):raise ValueError("Custom build command requires review")
    meta=re.sub(r"(?m)^(sdk|app_file|app_port|sdk_version):[^\r\n]*\r?\n?","",meta).rstrip()
    return "---\n"+meta+"\nsdk: static\napp_file: desk/index.html\n---\n"+(content[m.end():] if m else content)

def checked(base,name):
    p=base/name
    if p.is_symlink() or any(x.is_symlink() for x in p.rglob("*")):raise ValueError("Unexpected symlink")
    return p

def prepare(source,target):
    readme=checked(target,"README.md")
    content=readme.read_text(encoding="utf-8") if readme.exists() else ""
    normalized=static_readme(content)
    for name in NAMES:
        src=checked(source,name)
        if not src.exists():raise ValueError("Missing public artifact: "+name)
        dest=checked(target,name)
        if src.is_dir():shutil.copytree(src,dest,dirs_exist_ok=True)
        else:shutil.copy2(src,dest)
    readme.write_text(normalized,encoding="utf-8")
    print("HF_STATIC_BUNDLE_PREPARED: sdk=static app_file=desk/index.html; no app_port")

def self_test():
    sample="---\ntitle: ATLAS AI\nsdk: docker\napp_port: 7860\napp_file: old.html\n---\nDescription\n"
    result=static_readme(sample)
    assert "sdk: static\n" in result and "app_file: desk/index.html\n" in result
    assert "app_port:" not in result and "sdk: docker" not in result
    assert result.endswith("Description\n") and static_readme(result)==result
    with tempfile.TemporaryDirectory() as d:
        base=Path(d);source=base/"source";target=base/"target"
        source.mkdir();target.mkdir()
        (target/"README.md").write_text(sample)
        for name in NAMES:
            p=source/name
            if "." in name:p.write_text("test")
            else:p.mkdir();(p/"fixture.txt").write_text("test")
        prepare(source,target)
        assert (target/"desk/fixture.txt").read_text()=="test"
        assert (target/"README.md").read_text()==result
    print("HF static metadata and public copy self-test PASS")

if __name__=="__main__":
    if "--self-test" in sys.argv:self_test()
    else:prepare(Path(os.environ["ATLAS_HF_PUBLIC"]),Path(os.environ["ATLAS_HF_SPACE"]))
