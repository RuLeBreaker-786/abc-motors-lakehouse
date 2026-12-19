"""Local ABC Motors lab. Each published snapshot is rebuilt from the immutable Bronze batches."""
import argparse, csv, hashlib, json, re, tempfile
from collections import Counter
from datetime import date, datetime
from decimal import Decimal
from pathlib import Path

ROOT = Path(__file__).resolve().parent
FILES = {1: "calendar dealer_master dealer_sales model_catalog plant_master production_orders_cdc vehicle_master".split()}
for n in (2,3):
    FILES[n] = [f"fact_{t}_day{n}_incremental" for t in ("production","sales")]
EXPECTED = {1:(18,13,18478500),2:(20,14,20376000),3:(19,15,22059000)}

def require(ok, message):
    if not ok:
        raise ValueError(message)

def save_json(path, data):
    path.parent.mkdir(parents=True,exist_ok=True)
    path.write_text(json.dumps(data,indent=2,default=str),encoding="utf-8")

# Later batches may supply new master rows with their original Day 1 columns.
LATE = ("dealer_master","plant_master","vehicle_master","model_catalog")
def sources(root, day):
    extra = [n for n in LATE if day > 1 and (root/"input"/f"DAY{day}"/(n+".csv")).is_file()]
    return FILES[day]+extra

INSPECTIONS="quality_inspections.json"

def ingest_inspections(bronze,state,audit,bad):
    """Optional JSON array. Each count and rework duration belongs to one event."""
    from datetime import timezone
    path=bronze/INSPECTIONS
    if not path.exists():
        return
    try:
        events=json.loads(path.read_text(encoding="utf-8-sig"))
        require(isinstance(events,list) and events,"EXPECTED_NONEMPTY_JSON_ARRAY")
    except ValueError as exc:
        bad.append(dict(batch=bronze.name,file=path.name,reason=str(exc)))
        audit.append(dict(batch=bronze.name,source=path.stem,received=0,REJECT=1))
        return
    history=state.setdefault("quality_inspections",{})
    rejected=0
    for line,item in enumerate(events,1):
        try:
            require(isinstance(item,dict),"INVALID_EVENT")
            def text_field(k):
                x=item[k]
                require(isinstance(x,str) and x.strip(),"INVALID_"+k.upper())
                return x.strip()
            iid=text_field("inspection_id").upper()
            require(iid not in history,"DUPLICATE_INSPECTION")
            order=text_field("production_order_id")
            vin="".join(text_field("vin").upper().split())
            match=state["production"].get((order,vin))
            require(match and not match["_deleted"],"ORDER_VIN_MISMATCH")
            when=datetime.fromisoformat(text_field("inspection_ts").replace("Z","+00:00"))
            require(when.tzinfo is not None,"TIMEZONE_REQUIRED")
            ts=when.astimezone(timezone.utc).isoformat(timespec="microseconds")
            outcome=text_field("outcome").upper()
            require(outcome in ("PASS","FAIL","REWORK_PASS"),"INVALID_OUTCOME")
            count=item["defect_count"]
            require(type(count) is int and 0<=count<2**31,"INVALID_DEFECT_COUNT")
            hours=Decimal(str(item["rework_hours"]))
            require(hours.is_finite() and 0<=hours<1000000,"INVALID_REWORK")
            codes=item.get("defect_codes",[])
            require(isinstance(codes,list),"EXPECTED_CODE_LIST")
            clean=[]
            for code in codes:
                require(isinstance(code,str),"INVALID_DEFECT_CODE")
                code=re.sub(r"[\s-]+","_",code.strip().upper())
                require(re.fullmatch(r"[A-Z0-9_]+",code) and code not in ("UNKNOWN","NONE"),"INVALID_DEFECT_CODE")
                clean.append(code)
            require(len(clean)<=count,"MORE_CODES_THAN_DEFECTS")
            history[iid]=dict(inspection_id=iid,production_order_id=order,vin=vin,inspection_ts=ts,
                              outcome=outcome,defect_count=count,rework_hours=float(hours),
                              defect_codes=",".join(sorted(clean)),_batch=bronze.name,_source=path.name,_line=line)
        except (KeyError,ValueError,ArithmeticError,TypeError,OverflowError) as exc:
            rejected+=1
            bad.append(dict(batch=bronze.name,file=path.name,line=line,reason=str(exc),record=item))
    audit.append(dict(batch=bronze.name,source=path.stem,received=len(events),INSERT=len(events)-rejected,REJECT=rejected))

def inspection_rollups(state):
    groups={}
    for detail in state.get("quality_inspections",{}).values():
        groups.setdefault((detail["production_order_id"],detail["vin"]),[]).append(detail)
    result={}
    for k,events in groups.items():
        first=min(events,key=lambda d:(d["inspection_ts"],d["inspection_id"]))
        total=sum(d["defect_count"] for d in events)
        freq=Counter(c for d in events for c in d["defect_codes"].split(",") if c)
        primary=min(freq,key=lambda c:(-freq[c],c)) if freq else ("NONE" if total==0 else "UNKNOWN")
        result[k]=dict(defect_count=total,primary_defect_code=primary,
             rework_hours=float(sum(Decimal(str(d["rework_hours"])) for d in events)),
             first_pass_flag=int(first["outcome"]=="PASS" and first["defect_count"]==0 and first["rework_hours"]==0))
    return result

def land(root, day):
    """Copy exact bytes, then publish a manifest. Reject changes to a previously landed batch."""
    batch = f"DAY{day}"
    bronze = root/"lake"/"bronze"/batch
    files = {}
    names=[name+".csv" for name in sources(root,day)]
    if (root/"input"/batch/INSPECTIONS).exists():
        names.append(INSPECTIONS)
    for filename in names:
        raw = (root/"input"/batch/filename).read_bytes()
        files[filename] = hashlib.sha256(raw).hexdigest()
        dst = bronze/filename
        dst.parent.mkdir(parents=True,exist_ok=True)
        if dst.exists():
            require(dst.read_bytes()==raw, f"Bronze differs from input for {filename}")
        else:
            dst.write_bytes(raw)
    manifest = {"batch":batch,"files":files}
    path = bronze/"_manifest.json"
    if path.exists():
        require(json.loads(path.read_text())==manifest,"Manifest mismatch")
    else:
        save_json(path,manifest)
    return bronze

def key(code):
    return int(hashlib.sha256(code.encode()).hexdigest()[:15],16)+1

def money(v):
    return Decimal(v).quantize(Decimal("0.01"))

def transform(root,day):
    state = {t:{} for t in "calendar dealer_master model_catalog plant_master vehicle_master production sales".split()}
    audit, bad = [], []
    for n in range(1,day+1):
        bronze = land(root,n)
        for name in sources(root,n):
            kind = "production" if "production" in name else "sales" if "sales" in name else name
            table = state[kind]
            path = bronze/(name+".csv")
            with path.open(encoding="utf-8-sig",newline="") as f:
                rows = list(csv.DictReader(f))
            counts = Counter()
            seen = set()
            # Latest change wins within the batch. Day 1 has no change timestamp.
            for line,raw in sorted(enumerate(rows,2),key=lambda x:(x[1].get("change_timestamp",""),x[0]),reverse=True):
                try:
                    r = {k:v.strip() for k,v in raw.items()}
                    for c in ("dealer_code","plant_code","model_code","currency","status","fuel_type","primary_defect_code"):
                        if c in r:
                            r[c] = r[c].upper().replace(" ","_")
                    if "vin" in r:
                        r["vin"] = "".join(r["vin"].upper().split())
                        require(re.fullmatch("[A-HJ-NPR-Z0-9]{17}",r["vin"]),"INVALID_VIN")
                    if n>1 and kind not in LATE:
                        require(r["batch_id"]==bronze.name,"WRONG_BATCH")
                        datetime.fromisoformat(r["change_timestamp"])
                    op = r.get("operation","INSERT").upper()
                    require(op in ("INSERT","UPDATE","DELETE"),"INVALID_OPERATION")
                    if kind in LATE:
                        require(op=="INSERT","MASTER_INSERT_ONLY")
                        needed={"dealer_master":["dealer_name","region"],"plant_master":["plant_name"],
                                "vehicle_master":["model_code"],"model_catalog":["model_name","body_type"]}[kind]
                        require(all(r.get(c) for c in needed),"MISSING_MASTER_FIELDS")
                    if kind in ("sales","production"):
                        require(r.get("vin") and r.get("dealer_code" if kind=="sales" else "plant_code"),"MISSING_REFERENCE")
                    if kind=="production":
                        k = (r["production_order_id"],r["vin"])
                        previous = table.get(k,{})
                        if n==1:
                            r["completion_date"] = r["actual_completion"][:10]
                            r.update(first_pass_flag=None,defect_count=None,rework_hours=None,primary_defect_code="UNKNOWN")
                        else:
                            r["status"]="COMPLETED"
                            r["first_pass_flag"]=int(r["first_pass_flag"])
                            r["defect_count"]=int(r["defect_count"])
                            r["rework_hours"]=float(r["rework_hours"])
                            require(r["first_pass_flag"] in (0,1) and min(r["defect_count"],r["rework_hours"])>=0,"INVALID_QUALITY")
                            require(not r["first_pass_flag"] or not (r["defect_count"] or r["rework_hours"]),"FIRST_PASS_CONFLICT")
                            require((r["primary_defect_code"]=="NONE")== (r["defect_count"]==0),"DEFECT_CONFLICT")
                            r={**previous,**r}
                            if r.get("actual_completion","")[:10]!=r["completion_date"]:
                                r["actual_completion"]=""
                        r["units_produced"]=int(r["units_produced"])
                        r["actual_hours"]=float(r["actual_hours"]) if r["actual_hours"] else None
                        require(r["status"] in ("IN_PROGRESS","COMPLETED"),"UNEXPECTED_STATUS")
                        if r["status"]=="COMPLETED":
                            date.fromisoformat(r["completion_date"])
                            require(r["units_produced"]==1 and r["actual_hours"] is not None and r["actual_hours"]>=0,"INVALID_COMPLETION")
                    elif kind=="sales":
                        r["invoice_line_no"]=int(r["invoice_line_no"])
                        k=(r["invoice_id"],r["invoice_line_no"])
                        date.fromisoformat(r["invoice_date"])
                        if n==1:
                            r["gross_amount"]=r.pop("gross_sales_amount")
                            r["units_sold"]=r.pop("quantity")
                        r["units_sold"]=int(r["units_sold"])
                        require(r["currency"]=="INR" and r["units_sold"]!=0,"CHECK_CURRENCY_OR_QUANTITY")
                        for c in ("gross_amount","discount_amount","net_sales_amount"):
                            r[c]=money(r[c])
                        require(r["gross_amount"]-r["discount_amount"]==r["net_sales_amount"],"NET_MISMATCH")
                    else:
                        field={"calendar":"full_date","vehicle_master":"vin","dealer_master":"dealer_code",
                               "plant_master":"plant_code","model_catalog":"model_code"}[kind]
                        k=r[field]
                        if kind=="calendar":
                            require(date.fromisoformat(k).strftime("%Y%m%d")==r["date_key"],"BAD_DATE_KEY")
                            for c in ("day","month","quarter","year","week","date_key"):
                                r[c]=int(r[c])
                        if kind=="vehicle_master":
                            r["model_year"]=int(r["model_year"])
                        if kind=="plant_master":
                            r["capacity"]=int(r.pop("daily_capacity_units"))
                    require(all(k) if isinstance(k,tuple) else bool(k),"EMPTY_KEY")
                    require(k not in seen,"DUPLICATE_OR_SUPERSEDED")
                    old = table.get(k)
                    active = bool(old and not old["_deleted"] and old.get("status","COMPLETED")=="COMPLETED")
                    require((op=="INSERT") != active,"OPERATION_KEY_CONFLICT")
                    if old:
                        require(old.get("vin")==r.get("vin"),"VIN_CHANGED")
                        if old.get("change_timestamp"):
                            require(r["change_timestamp"]>old["change_timestamp"],"STALE_CHANGE")
                    seen.add(k)
                    r.update(_batch=bronze.name,_source=path.name,_line=line,_deleted=op=="DELETE")
                    table[k]=r
                    counts[op]+=1
                except (ValueError,KeyError,ArithmeticError,AttributeError) as exc:
                    bad.append(dict(batch=bronze.name,file=path.name,line=line,reason=str(exc),record=raw))
                    counts["REJECT"]+=1
            audit.append(dict(batch=bronze.name,source=name,received=len(rows),**counts))
        ingest_inspections(bronze,state,audit,bad)
    return state,audit,bad

def unresolved(s):
    # Never add placeholders to Silver. Each Gold rebuild resolves against the latest masters.
    p=[r for r in s["production"].values() if not r["_deleted"] and r["status"]=="COMPLETED"]
    a=[r for r in s["sales"].values() if not r["_deleted"]]
    return {
        "dealer":sorted({r["dealer_code"] for r in a}-set(s["dealer_master"])),
        "plant":sorted({r["plant_code"] for r in p}-set(s["plant_master"])),
        "vehicle":sorted({r["vin"] for r in p+a}-set(s["vehicle_master"])),
        "model":sorted({r["model_code"] for r in s["vehicle_master"].values()}-set(s["model_catalog"]))}

def build_gold(s):
    missing=unresolved(s)
    def resolve(kind, value):
        return -1 if value in missing[kind] else key(value)
    def dim(name,code):
        return [{**r,name+"_key":key(k)} for k,r in s[code].items()]
    dates=s["calendar"]
    vehicles=dim("vehicle","vehicle_master")
    for v in vehicles:
        model=s["model_catalog"].get(v["model_code"],dict(model_name="Unknown",body_type="Unknown"))
        v.update(model_name=model["model_name"],body_type=model["body_type"])
    dealers=dim("dealer","dealer_master")
    plants=dim("plant","plant_master")
    if missing["dealer"]:
        dealers.append(dict(dealer_key=-1,dealer_code="UNKNOWN",dealer_name="Unknown",region="UNKNOWN"))
    if missing["plant"]:
        plants.append(dict(plant_key=-1,plant_code="UNKNOWN",plant_name="Unknown"))
    if missing["vehicle"]:
        vehicles.append(dict(vehicle_key=-1,vin="UNKNOWN",model_code="UNKNOWN",model_name="Unknown"))
    defects={"UNKNOWN":-1,"NONE":0}
    for event in s.get("quality_inspections",{}).values():
        for code in event["defect_codes"].split(","):
            if code: defects.setdefault(code,key(code))
    prod,sales=[],[]
    completion={}
    rollups=inspection_rollups(s)
    for r in s["production"].values():
        if r["_deleted"] or r["status"]!="COMPLETED":
            continue
        # A complete inspection history overrides aggregate CDC fields, never add both.
        r={**r,**rollups.get((r["production_order_id"],r["vin"]),{})}
        code=r["primary_defect_code"]
        defects.setdefault(code,key(code))
        completion[r["vin"]]=date.fromisoformat(r["completion_date"])
        hours=None
        if r.get("actual_completion") and r.get("actual_start"):
            hours=(datetime.fromisoformat(r["actual_completion"])-datetime.fromisoformat(r["actual_start"])).total_seconds()/3600
        prod.append(dict(r,date_key=dates[r["completion_date"]]["date_key"],vehicle_key=resolve("vehicle",r["vin"]),
                         plant_key=resolve("plant",r["plant_code"]),defect_key=defects[code],cycle_time_hours=hours))
    sold=set()
    for r in sorted(s["sales"].values(),key=lambda r:r["invoice_date"]):
        if r["_deleted"]:
            continue
        vin=r["vin"]
        lead=None
        if r["units_sold"]>0 and vin not in sold:
            if vin in completion:
                lead=(date.fromisoformat(r["invoice_date"])-completion[vin]).days
                require(lead>=0,"Invoice before completion")
            sold.add(vin)
        sales.append(dict(r,date_key=dates[r["invoice_date"]]["date_key"],vehicle_key=resolve("vehicle",vin),
                          dealer_key=resolve("dealer",r["dealer_code"]),production_to_sale_days=lead))
    return dict(dim_date=list(dates.values()),dim_vehicle=vehicles,dim_plant=plants,
                dim_dealer=dealers,
                dim_defect=[dict(defect_code=c,defect_key=k) for c,k in defects.items()],
                fact_production=prod,fact_sales=sales)

def publish(folder,rows):
    import pyarrow as pa
    import pyarrow.parquet as pq
    # Use the union of keys because baseline and CDC rows have different columns.
    columns=sorted(set().union(*(r.keys() for r in rows)))
    types={"defect_count":pa.int64(),"first_pass_flag":pa.int64(),"rework_hours":pa.float64(),
           "gross_amount":pa.decimal128(18,2),"discount_amount":pa.decimal128(18,2),"net_sales_amount":pa.decimal128(18,2)}
    table=pa.table({c:pa.array([r.get(c) for r in rows],type=types.get(c)) for c in columns})
    folder.parent.mkdir(parents=True,exist_ok=True)
    pq.write_table(table,folder.with_suffix(".parquet"))
    with folder.with_suffix(".csv").open("w",newline="",encoding="utf-8") as f:
        writer=csv.DictWriter(f,fieldnames=columns)
        writer.writeheader()
        writer.writerows(rows)

def run(day,root=ROOT):
    batch=f"DAY{day}"
    lake=root/"lake"
    state,audit,bad=transform(root,day)
    save_json(lake/"audit"/batch/"counts.json",audit)
    save_json(lake/"quarantine"/batch/"rejected.json",bad)
    require(not bad,f"{len(bad)} rejected rows. Check lake/quarantine/{batch}/rejected.json. No new snapshot published.")
    gold=build_gold(state)
    p,s=gold["fact_production"],gold["fact_sales"]
    total=sum(r["net_sales_amount"] for r in s)
    actual=(len(p),len(s),total)
    require(actual==EXPECTED[day],f"Reference mismatch {actual} vs {EXPECTED[day]}")
    known=[r for r in p if r["first_pass_flag"] is not None]
    summary=dict(batch=batch,production=len(p),sales=len(s),net_revenue_inr=str(total),
                 completed_unsold=len({r["vin"] for r in p}-{r["vin"] for r in s}),
                 known_quality=len(known),known_defects=sum(r["defect_count"] for r in known) if known else None)
    target=lake/"snapshots"/batch
    target.parent.mkdir(exist_ok=True)
    with tempfile.TemporaryDirectory(dir=lake) as work:
        stage=Path(work)/batch
        for name,table in state.items():
            publish(stage/"silver"/name,list(table.values()))
        for name,rows in gold.items():
            publish(stage/"gold"/name,rows)
        save_json(stage/"summary.json",summary)
        if target.exists():
            for file in stage.rglob("*.*"):
                if file.suffix in (".csv",".json"):
                    require(file.read_bytes()==(target/file.relative_to(stage)).read_bytes(),"Replay differs from stored snapshot")
            print("REPLAY verified. Published tables unchanged.")
        else:
            stage.rename(target)
    print(f"PASS {batch} | Production {len(p)} | Sales {len(s)} | INR {total:,.2f} | Unsold {summary['completed_unsold']}")
    print(target)
    return summary

if __name__=="__main__":
    parser=argparse.ArgumentParser()
    parser.add_argument("day",type=int,choices=(1,2,3))
    args=parser.parse_args()
    run(args.day)
