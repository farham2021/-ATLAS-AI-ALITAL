"""Read-only, lossless archive export. Never deletes database rows."""
import os, subprocess, gzip, hashlib, json, pathlib, tempfile, urllib.request, urllib.parse
TABLES=("atlas_hourly_signal_snapshots","atlas_deep_4h_snapshots")
def main():
    db=os.environ["DATABASE_URL"]
    base=os.environ["SUPABASE_URL"].rstrip("/")
    key=os.environ["SUPABASE_SERVICE_ROLE_KEY"]
    bucket="atlas-private-archive"
    headers={"apikey":key,"Authorization":"Bearer "+key}
    def request(path,method="GET",data=None,extra=None):
        with urllib.request.urlopen(urllib.request.Request(base+"/storage/v1/"+path,data=data,method=method,headers={**headers,**(extra or {})}),timeout=120) as r:
            return r.read()
    info=json.loads(request("bucket/"+bucket))
    if info.get("public") is not False: raise RuntimeError("private bucket required")
    with tempfile.TemporaryDirectory() as d:
        for table in TABLES:
            p=pathlib.Path(d)/ (table+".jsonl.gz")
            sql=f"COPY (SELECT row_to_json(t) FROM public.{table} t ORDER BY id) TO STDOUT"
            # COPY text escapes JSON; preserve the exact COPY stream for restoration.
            with gzip.open(p,"wb") as out:
                proc=subprocess.Popen(["psql","-X","-v","ON_ERROR_STOP=1","-c",sql],env={**os.environ,"PGDATABASE":db},stdout=subprocess.PIPE)
                for chunk in iter(lambda:proc.stdout.read(1024*1024),b""): out.write(chunk)
                if proc.wait(): raise RuntimeError("export failed")
            data=p.read_bytes()
            digest=hashlib.sha256(data).hexdigest()
            if len(data)>45*1024*1024: raise RuntimeError("archive exceeds conservative object limit; partition required")
            name=table+"/"+digest+".copy.gz"
            path="object/"+bucket+"/"+name
            request(path,"POST",data,{"Content-Type":"application/gzip","x-upsert":"true"})
            downloaded=request("object/authenticated/"+bucket+"/"+name)
            if hashlib.sha256(downloaded).hexdigest()!=digest: raise RuntimeError("archive checksum mismatch")
            print(json.dumps({"table":table,"object":name,"sha256":digest,"bytes":len(data),"status":"verified_bytes_only"}))
if __name__=="__main__": main()
