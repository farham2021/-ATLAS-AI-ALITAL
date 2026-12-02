"""Lossless bounded archive; delete only verified unchanged rows in explicit apply mode."""
import os, subprocess, gzip, hashlib, json, urllib.request, urllib.error, datetime
TABLES={"atlas_hourly_signal_snapshots":7,"atlas_deep_4h_snapshots":14}
def main():
    db=os.environ["DATABASE_URL"]
    base=os.environ["SUPABASE_URL"].rstrip("/")
    key=os.environ["SUPABASE_SERVICE_ROLE_KEY"]
    bucket="atlas-private-archive"
    apply=os.getenv("ATLAS_ARCHIVE_APPLY")=="true"
    headers={"apikey":key,"Authorization":"Bearer "+key}
    def sql(q):
        return subprocess.check_output(["psql","-X","-qAt","-v","ON_ERROR_STOP=1","-c",q],env={**os.environ,"PGDATABASE":db})
    def request(path,method="GET",data=None,extra=None):
        with urllib.request.urlopen(urllib.request.Request(base+"/storage/v1/"+path,data=data,method=method,headers={**headers,**(extra or {})}),timeout=120) as r:
            return r.read()
    try: info=json.loads(request("bucket/"+bucket))
    except urllib.error.HTTPError as e:
        if e.code!=404: raise
        request("bucket","POST",json.dumps({"id":bucket,"name":bucket,"public":False}).encode(),{"Content-Type":"application/json"})
        info=json.loads(request("bucket/"+bucket))
    if info.get("public") is not False: raise RuntimeError("private bucket required")
    for table,days in TABLES.items():
        cutoff=(datetime.datetime.now(datetime.timezone.utc)-datetime.timedelta(days=days)).isoformat()
        cursor=0
        while True:
            raw=sql(f"SELECT jsonb_build_object('row',to_jsonb(t),'hash',md5(to_jsonb(t)::text)) FROM public.{table} t WHERE captured_at < '{cutoff}'::timestamptz AND id>{cursor} ORDER BY id LIMIT 50")
            rows=[json.loads(line) for line in raw.splitlines()]
            if not rows: break
            cursor=int(rows[-1]["row"]["id"])
            data=gzip.compress(raw,mtime=0)
            if len(data)>45*1024*1024: raise RuntimeError("chunk exceeds object limit")
            digest=hashlib.sha256(data).hexdigest()
            name=f"{table}/{rows[0]['row']['id']}-{cursor}-{digest}.jsonl.gz"
            request("object/"+bucket+"/"+name,"POST",data,{"Content-Type":"application/gzip","x-upsert":"true"})
            downloaded=request("object/authenticated/"+bucket+"/"+name)
            if hashlib.sha256(downloaded).hexdigest()!=digest or gzip.decompress(downloaded)!=raw: raise RuntimeError("archive verification failed")
            # Verify PostgreSQL can reconstruct every typed row, without writing it.
            for row in rows:
                payload=json.dumps(row["row"],ensure_ascii=False,separators=(",",":")).replace("'","''")
                check=sql(f"SELECT md5(to_jsonb(jsonb_populate_record(NULL::public.{table},'{payload}'::jsonb))::text)").decode().strip()
                if check!=row["hash"]: raise RuntimeError("typed restore mismatch")
            if apply:
                pairs=",".join(f"({int(row['row']['id'])},'{row['hash']}')" for row in rows)
                deleted=sql(f"WITH d AS (DELETE FROM public.{table} t USING (VALUES {pairs}) AS v(id,h) WHERE t.id=v.id AND md5(to_jsonb(t)::text)=v.h RETURNING t.id) SELECT count(*) FROM d").decode().strip()
                if int(deleted)!=len(rows): raise RuntimeError("concurrent change; stop")
            print(json.dumps({"table":table,"object":name,"sha256":digest,"rows":len(rows),"applied":apply}),flush=True)
if __name__=="__main__": main()
