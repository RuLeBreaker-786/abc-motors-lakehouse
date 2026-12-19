"""ABC Motors DAY3 publication and Athena checks. Requires AWS CLI, Terraform and PyArrow."""
import argparse,json,re,subprocess,tempfile,time
from pathlib import Path
from decimal import Decimal
import pyarrow.parquet as pq

HERE=Path(__file__).resolve().parent
TF=HERE.parent/"infra"/"terraform"
LAKE="abc-motors-dev-lake-e3163c5d"
RESULTS="abc-motors-dev-athena-results-e3163c5d"
DB="abc_motors_dev_lake"
WG="abc-motors-dev-analytics"
COUNTS=dict(dim_date=75,dim_vehicle=20,dim_dealer=3,dim_plant=2,dim_defect=3,fact_sales=15,fact_production=19)
TYPES={"string":"string","int64":"bigint","double":"double","bool":"boolean","decimal128(18, 2)":"decimal(18,2)"}

def check(ok,msg):
    if not ok: raise SystemExit(msg)

def aws(*args,binary=False):
    cmd=["aws",*map(str,args),"--region","ap-southeast-2","--profile","abc-motors","--no-cli-pager","--output","json"]
    result=subprocess.run(cmd,stdout=subprocess.PIPE)
    check(result.returncode==0,"AWS command failed. Review the error above.")
    return result.stdout if binary else json.loads(result.stdout or b"{}")

def read(key):
    return aws("s3","cp",f"s3://{LAKE}/{key}","-","--only-show-errors",binary=True)

def tf(name):
    return subprocess.check_output(["terraform","-chdir="+str(TF),"output","-raw",name],text=True).strip()

def current():
    check(tf("lake_bucket")==LAKE and tf("athena_results_bucket")==RESULTS,"Unexpected project buckets")
    check(aws("sts","get-caller-identity")["Account"]==tf("state_machine_arn").split(":")[4],"Unexpected AWS account")
    obj=json.loads(read("audit/current.json"))
    check(obj["day"]==3,"DAY3 has not committed. Run the Step 20 status check.")
    run=obj["history"]["DAY3"]["run"]
    check(re.fullmatch(r"DAY3/[0-9a-f]{32}",run) and obj["gold"]=="gold/"+run,"Unexpected snapshot path")
    return run

def inspect(folder):
    tables={}
    columns={}
    for name,count in COUNTS.items():
        t=pq.read_table(folder/(name+".parquet"))
        check(t.num_rows==count,f"Unexpected {name} count: {t.num_rows}")
        tables[name]=t.to_pylist()
        columns[name]=[dict(name=c.name,type=TYPES[str(c.type)]) for c in t.schema]
        print(name,t.num_rows)
    p,s=tables["fact_production"],tables["fact_sales"]
    check(len({(r["production_order_id"],r["vin"]) for r in p})==19 and len({(r["invoice_id"],r["invoice_line_no"]) for r in s})==15,"Duplicate fact keys")
    for d in ("vehicle","date","plant","dealer","defect"):
        field=d+"_key"
        keys={r[field] for r in tables["dim_"+d]}
        check(len(keys)==len(tables["dim_"+d]) and None not in keys,"Invalid dimension keys")
        facts=p+s if d in ("vehicle","date") else s if d=="dealer" else p
        check(all(r[field] in keys for r in facts),"Unresolved "+field)
    check(all(r["currency"]=="INR" and r["gross_amount"]-r["discount_amount"]==r["net_sales_amount"] for r in s),"Invalid invoice")
    check(sum(r["net_sales_amount"] for r in s)==Decimal("22059000"),"Check net revenue")
    return columns

def prepare(run):
    with tempfile.TemporaryDirectory() as tmp:
        folder=Path(tmp)
        for table in COUNTS:
            (folder/(table+".parquet")).write_bytes(read(f"gold/{run}/{table}.parquet"))
        columns=inspect(folder)
        prefix=f"analytics/{run}/"
        existing={r["Key"] for r in aws("s3api","list-objects-v2","--bucket",LAKE,"--prefix",prefix).get("Contents",[])}
        check(existing<={prefix+t+"/data.parquet" for t in COUNTS},"Unexpected analytics objects. Inspect before continuing.")
        for t in COUNTS:
            dest=prefix+t+"/data.parquet"
            path=folder/(t+".parquet")
            if dest not in existing:
                aws("s3api","put-object","--bucket",LAKE,"--key",dest,"--body",path,"--if-none-match","*")
            check(read(dest)==path.read_bytes(),"Analytics content mismatch: "+t)
    check(current()==run,"Snapshot changed during publication")
    target=TF/"abc-analytics.tf"
    body=(HERE/target.name).read_bytes()
    check(not target.exists() or target.read_bytes().replace(b"\r\n",b"\n")==body.replace(b"\r\n",b"\n"),"Existing abc-analytics.tf differs. Review before replacing.")
    target.write_bytes(body)
    (TF/"abc-snapshot.auto.tfvars.json").write_text(json.dumps({"abc_snapshot":{"run":run,"columns":columns}},indent=2),encoding="ascii")
    print("READY: 7 verified tables for",run)

def query(run):
    for t in COUNTS:
        location=aws("glue","get-table","--database-name",DB,"--name",t)["Table"]["StorageDescriptor"]["Location"]
        check(location==f"s3://{LAKE}/analytics/{run}/{t}/","Wrong table location: "+t)
    wg=aws("athena","get-work-group","--work-group",WG)["WorkGroup"]["Configuration"]
    check(wg["EnforceWorkGroupConfiguration"] and wg["ResultConfiguration"]["OutputLocation"]==f"s3://{RESULTS}/queries/","Check Athena settings")
    for file in sorted((HERE/"sql").glob("*.sql")):
        print(file.name,flush=True)
        q=aws("athena","start-query-execution","--work-group",WG,"--query-execution-context","Database="+DB+",Catalog=AwsDataCatalog","--query-string","file://"+str(file))["QueryExecutionId"]
        for _ in range(60):
            status=aws("athena","get-query-execution","--query-execution-id",q)["QueryExecution"]["Status"]
            if status["State"] in ("SUCCEEDED","FAILED","CANCELLED"): break
            time.sleep(2)
        check(status["State"]=="SUCCEEDED",str(status))
        rows=aws("athena","get-query-results","--query-execution-id",q)["ResultSet"]["Rows"]
        data=[[c.get("VarCharValue","NULL") for c in row["Data"]] for row in rows]
        for row in data: print(" | ".join(row))
        if file.name.startswith("01"):
            check([Decimal(v) for v in data[1]]==[75,20,2,3,3,19,15,22059000,4],"Athena reconciliation mismatch")
            print("PASS DAY3 Athena reconciliation")

if __name__=="__main__":
    parser=argparse.ArgumentParser()
    parser.add_argument("action",choices=["prepare","query"])
    action=parser.parse_args().action
    (prepare if action=="prepare" else query)(current())
