"""Apply one DAY1/2/3 manifest. Commit the S3 state pointer only after writing and checking the results."""
import hashlib, json, os, re, tempfile, uuid
from pathlib import Path
import boto3
from botocore.exceptions import ClientError
import pyarrow.parquet as pq
from core import INSPECTIONS,LATE,unresolved,FILES,EXPECTED,transform,build_gold,publish,require

def encode(value):
    return json.dumps(value,sort_keys=True,default=str).encode()

def handler(event,context):
    bucket=os.environ["LAKE_BUCKET"]
    require(bucket.startswith("abc-motors-dev-lake-"),"Unexpected lake bucket")
    s3=boto3.client("s3")
    request=uuid.uuid4().hex
    def get(key):
        return s3.get_object(Bucket=bucket,Key=key)["Body"].read()
    def put(key,body,**kw):
        s3.put_object(Bucket=bucket,Key=key,Body=body,**kw)
    def log(key,obj):
        put(key,encode(obj),ContentType="application/json")
    pointer="audit/current.json"
    try:
        key=event.get("manifest_key") or event.get("detail",{}).get("object",{}).get("key","")
        if "detail" in event:
            require(event["detail"]["bucket"]["name"]==bucket,"Foreign event")
        match=re.fullmatch(r"bronze/DAY([123])/_manifest\.json",key)
        require(match,"Expected bronze/DAY1, DAY2 or DAY3 manifest")
        day=int(match[1])
        batch=f"DAY{day}"
        manifest=json.loads(get(key))
        files=manifest["files"]
        required={x+".csv" for x in FILES[day]}
        allowed=required|{INSPECTIONS}|({x+".csv" for x in LATE} if day>1 else set())
        require(manifest["batch"]==batch and required<=set(files)<=allowed,"Invalid manifest")
        digest=hashlib.sha256(encode(manifest)).hexdigest()
        try:
            obj=s3.get_object(Bucket=bucket,Key=pointer)
            last=json.loads(obj["Body"].read())
            guard={"IfMatch":obj["ETag"]}
        except ClientError as e:
            if e.response["Error"]["Code"]!="NoSuchKey":
                raise
            last={"day":0,"history":{}}
            guard={"IfNoneMatch":"*"}
        history=last["history"]
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp)
            src=root/"input"/batch
            src.mkdir(parents=True)
            for name,checksum in files.items():
                raw=get(f"bronze/{batch}/{name}")
                require(hashlib.sha256(raw).hexdigest()==checksum,"Checksum mismatch for "+name)
                (src/name).write_bytes(raw)
            if batch in history:
                require(history[batch]["digest"]==digest,"Conflicting batch replay")
                return {"status":"REPLAY","batch":batch,"current_day":last["day"]}
            require(day==last["day"]+1,"Process batches in order")
            state=None
            if day>1:
                # Decimal values are restored by Parquet. Rebuild the in-memory business keys.
                state={}
                keys={"production":["production_order_id","vin"],"sales":["invoice_id","invoice_line_no"],
                      "vehicle_master":["vin"],"model_catalog":["model_code"],"calendar":["full_date"],
                      "plant_master":["plant_code"],"dealer_master":["dealer_code"]}
                if last.get("has_inspections"):
                    keys["quality_inspections"]=["inspection_id"]
                for table,cols in keys.items():
                    path=root/(table+".parquet")
                    path.write_bytes(get(last["silver"]+"/"+path.name))
                    rows=pq.ParquetFile(path).read(use_threads=False).to_pylist()
                    state[table]={(tuple(r[c] for c in cols) if len(cols)>1 else r[cols[0]]):r for r in rows}
            before=unresolved(state) if state else {}
            state,audit,bad=transform(root,day,state)
            run=f"{batch}/{request}"
            log("audit/"+run+"/counts.json",audit)
            if bad:
                log("quarantine/"+run+"/rejected.json",bad)
                raise ValueError("Rejected rows. Inspect quarantine/"+run)
            pending=unresolved(state)
            log("audit/"+run+"/dimensions.json",dict(
                pending=pending,resolved={k:sorted(set(v)-set(pending[k])) for k,v in before.items()}))
            gold=build_gold(state)
            prod,sales=gold["fact_production"],gold["fact_sales"]
            total=sum(r["net_sales_amount"] for r in sales)
            require((len(prod),len(sales),total)==EXPECTED[day],"Sample reconciliation failed")
            summary=dict(batch=batch,production=len(prod),sales=len(sales),net_revenue_inr=str(total),
                         completed_unsold=len({r["vin"] for r in prod}-{r["vin"] for r in sales}),
                         known_quality=sum(r["first_pass_flag"] is not None for r in prod))
            for layer,tables in [("silver",{k:list(v.values()) for k,v in state.items()}),("gold",gold)]:
                for name,rows in tables.items():
                    publish(root/name,rows)
                    path=root/(name+".parquet")
                    target=f"{layer}/{run}/{path.name}"
                    body=path.read_bytes()
                    put(target,body)
                    require(get(target)==body,"Read-back mismatch "+name)
            log("audit/"+run+"/summary.json",summary)
            history[batch]={"digest":digest,"summary":summary,"run":run}
            commit=dict(day=day,has_inspections=bool(state.get("quality_inspections")),history=history,silver="silver/"+run,gold="gold/"+run)
            put(pointer,encode(commit),ContentType="application/json",**guard)
            print(json.dumps(summary))
            return dict(status="COMMITTED",gold=commit["gold"],**summary)
    except Exception as exc:
        log("audit/failures/"+request+".json",dict(error=str(exc),kind=type(exc).__name__))
        raise
