"""Build the ATLAS installable shell, reproducible PNG icons, and native static bundle.
No network, private data, credentials, or market snapshots are copied by this builder.
"""
import argparse
import hashlib
from html.parser import HTMLParser
import json
from pathlib import Path
import math
import shutil
import struct
import zlib
from urllib.parse import urlsplit, unquote

ROOT=Path(__file__).resolve().parents[1]
def chunk(kind,data):
    return struct.pack(">I",len(data))+kind+data+struct.pack(">I",zlib.crc32(kind+data)&0xffffffff)
def png_icon(path,size,maskable=False):
    bg=(15,23,42);blue=(56,189,248);green=(34,197,94)
    polygon=[(256,108),(128,396),(182,396),(210,330),(302,330),(330,396),(384,396)]
    hole=[(232,280),(256,222),(280,280)]
    def inside(x,y,poly):
        found=False
        for (x1,y1),(x2,y2) in zip(poly,poly[1:]+poly[:1]):
            if (y1>y)!=(y2>y) and x<(x2-x1)*(y-y1)/(y2-y1)+x1:found=not found
        return found
    def rounded(x,y,lo,hi,r):
        dx=max(lo+r-x,0,x-(hi-r));dy=max(lo+r-y,0,y-(hi-r))
        return dx*dx+dy*dy<=r*r
    pixels=bytearray()
    for iy in range(size):
        pixels.append(0)
        for ix in range(size):
            x=(ix+.5)*512/size;y=(iy+.5)*512/size
            if maskable:x=(x-256)/.75+256;y=(y-256)/.75+256
            color=bg
            if rounded(x,y,17,495,99) and not rounded(x,y,31,481,85):color=blue
            if inside(x,y,polygon) and not inside(x,y,hole):color=blue
            if (x-256)**2+(y-428)**2<=14**2:color=green
            pixels.extend(color)
    path.write_bytes(b"\x89PNG\r\n\x1a\n"+chunk(b"IHDR",struct.pack(">IIBBBBB",size,size,8,2,0,0,0))+chunk(b"IDAT",zlib.compress(bytes(pixels),9))+chunk(b"IEND",b""))
class Refs(HTMLParser):
    def __init__(self):super().__init__();self.urls=set()
    def handle_starttag(self,tag,attrs):
        a=dict(attrs)
        if tag=="script" and a.get("src"):self.urls.add(a["src"])
        if tag=="link" and a.get("href"):self.urls.add(a["href"])
def build(folder,site):
    for name,size,maskable in (("icon-180.png",180,False),("icon-192.png",192,False),("icon-512.png",512,False),("icon-maskable-512.png",512,True)):
        png_icon(folder/name,size,maskable)
    shell={"./index.html","./trading-lab.html","./manifest.webmanifest","./icon.svg","./icon-180.png","./icon-192.png","./icon-512.png","./icon-maskable-512.png"}
    for page in ("index.html","trading-lab.html"):
        p=Refs();p.feed((folder/page).read_text(encoding="utf-8"))
        for raw in p.urls:
            u=urlsplit(raw)
            if u.scheme or u.netloc or not u.path:continue
            if u.path.startswith("/"):raise ValueError("absolute local shell reference "+raw)
            shell.add(raw if raw.startswith(("./","../")) else "./"+raw)
    # Keep shared CSS/modules referenced dynamically by static pages available offline.
    for pattern in ("*.js","*.css","*.mjs"):
        for p in folder.glob(pattern):
            if p.name not in ("sw.js","atlas-notification-sw.js"):shell.add("./"+p.name)
    for p in (site/"assets").glob("*"):
        if p.is_file() and p.suffix in (".js",".css",".mjs"):shell.add("../assets/"+p.name)
    entries=[]
    for url in sorted(shell):
        p=(folder/unquote(urlsplit(url).path)).resolve()
        if not p.is_relative_to(site.resolve()) or not p.is_file():raise ValueError("shell asset missing "+url)
        if p.name.endswith(".jev.json") or p.name=="coinglass_snapshot.json":raise ValueError("market cache forbidden")
        entries.append((url,hashlib.sha256(p.read_bytes()).hexdigest()))
    sw=(ROOT/"docs/sw.js").read_text()
    version=hashlib.sha256((sw+json.dumps(entries,separators=(",",":"))).encode()).hexdigest()[:16]
    sw=sw.replace("__ATLAS_BUILD_ID__",version).replace('"__ATLAS_SHELL_PLACEHOLDER__"',json.dumps([url for url,_ in entries],separators=(",",":")))
    (folder/"sw.js").write_text(sw,encoding="utf-8")
    print("ATLAS shell",folder.name,version,len(entries),"public assets; zero market snapshots")
def native_bundle(dest,public_url):
    u=urlsplit(public_url)
    if u.scheme!="https" or u.hostname!="farham2021.github.io" or u.path!="/atlas-terminal/atlas_state.jev.json" or u.query or u.fragment:raise ValueError("unexpected native public origin")
    dest.mkdir(parents=True,exist_ok=True)
    # Copy only the web modules, not any generated data or repository contents.
    for p in (ROOT/"docs").iterdir():
        if p.is_file() and p.suffix in (".html",".js",".css",".webmanifest",".svg"):shutil.copy2(p,dest/p.name)
    shutil.copytree(ROOT/"assets",dest/"assets",dirs_exist_ok=True,ignore=shutil.ignore_patterns("*.json","*.csv"))
    for name,size,maskable in (("icon-180.png",180,False),("icon-192.png",192,False),("icon-512.png",512,False),("icon-maskable-512.png",512,True)):
        png_icon(dest/name,size,maskable)
    p=dest/"assets/atlas-ui.js";js=p.read_text()
    if js.count("const NATIVE_STATE_URL=null;")!=1:raise ValueError("native transport marker")
    p.write_text(js.replace("const NATIVE_STATE_URL=null;","const NATIVE_STATE_URL="+json.dumps(public_url)+";"))
    # Native WebView is served from its own local HTTPS origin, so use root-relative local modules.
    for p in dest.glob("*.html"):
        p.write_text(p.read_text().replace("../assets/","./assets/"),encoding="utf-8")
    (dest/"sw.js").unlink(missing_ok=True)
    (dest/"atlas-notification-sw.js").unlink(missing_ok=True)
    assert not list(dest.rglob("*.jev.json"))
    print("Native bundled shell; remote read-only verified JEV; no embedded market or private data")
def main():
    p=argparse.ArgumentParser()
    p.add_argument("--site",type=Path);p.add_argument("--native",type=Path)
    p.add_argument("--public-url",default="https://farham2021.github.io/atlas-terminal/atlas_state.jev.json")
    args=p.parse_args()
    if args.site:
        for folder in (args.site/"desk",args.site/"docs"):build(folder,args.site)
    elif args.native:native_bundle(args.native,args.public_url)
    else:p.error("choose --site or --native")
if __name__=="__main__":main()
