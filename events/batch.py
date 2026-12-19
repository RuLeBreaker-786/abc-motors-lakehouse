"""Run from the project root with the existing AWS CLI and Python. No pip installs."""
import hashlib, json, subprocess, sys, tempfile, time
from pathlib import Path
BUCKET="abc-motors-dev-lake-e3163c5d"
RULE="abc-motors-dev-manifest-arrived"
ROOT=Path(__file__).resolve().parent.parent

def check(ok,msg):
    if not ok: raise SystemExit(msg)

def aws(*args,raw=False):
    cmd=["aws",*args,"--profile","abc-motors","--region","ap-southeast-2","--no-cli-pager","--output","json"]
    p=subprocess.run(cmd,stdout=subprocess.PIPE)
    check(p.returncode==0,"AWS command failed. Stop here and inspect the error above.")
    return p.stdout if raw else json.loads(p.stdout or b"{}")

def tf(name):
    return subprocess.check_output(["terraform","-chdir="+str(ROOT/"infra"/"terraform"),"output","-raw",name],text=True).strip()

def read(key):
    return aws("s3","cp",f"s3://{BUCKET}/{key}","-","--only-show-errors",raw=True)

def pattern_tests(pattern):
    with tempfile.TemporaryDirectory() as temp:
        path=Path(temp)/"pattern.json"
        path.write_text(pattern,encoding="ascii")
        sample=Path(temp)/"sample.json"
        for bucket,key,expect in [(BUCKET,"bronze/DAY2/_manifest.json",True),(BUCKET,"bronze/DAY2/fact_sales_day2_incremental.csv",False),("unrelated-sample-bucket","bronze/DAY2/_manifest.json",False)]:
            event={"version":"0","id":"12345678-1234-1234-1234-123456789012","account":"123456789012",
                   "source":"aws.s3","time":"2026-12-16T09:00:00Z","region":"ap-southeast-2",
                   "resources":["arn:aws:s3:::"+bucket],"detail-type":"Object Created",
                   "detail":{"bucket":{"name":bucket},"object":{"key":key}}}
            sample.write_text(json.dumps(event),encoding="ascii")
            match=aws("events","test-event-pattern","--event-pattern","file://"+str(path),"--event","file://"+str(sample))["Result"]
            check(match==expect,"Rule mismatch for "+key)
            print("Pattern PASS",bucket,key,match)

def upload(n):
    day="DAY"+str(n)
    folder=ROOT/"lake"/"bronze"/day
    files=sorted(folder.glob("*.csv"))
    if (folder/"quality_inspections.json").exists():files.append(folder/"quality_inspections.json")
    m=folder/"_manifest.json"
    manifest=json.loads(m.read_bytes())
    expected={f"fact_{kind}_day{n}_incremental.csv" for kind in ("sales","production")}
    expected |= {p.name for p in files} & {"quality_inspections.json","vehicle_master.csv","model_catalog.csv","dealer_master.csv","plant_master.csv"}
    check({p.name for p in files}==expected and manifest["batch"]==day and
          manifest["files"]=={p.name:hashlib.sha256(p.read_bytes()).hexdigest() for p in files},"Recheck local CSVs and manifest")
    prefix="bronze/"+day+"/"
    existing={i["Key"] for i in aws("s3api","list-objects-v2","--bucket",BUCKET,"--prefix",prefix).get("Contents",[])}
    check(prefix+m.name not in existing,"Manifest already present. Use status, do not upload again.")
    for p in files+[m]:
        k=prefix+p.name
        if k not in existing:
            aws("s3api","put-object","--bucket",BUCKET,"--key",k,"--body",str(p),"--if-none-match","*")
        check(read(k)==p.read_bytes(),"Existing S3 content differs for "+k)
        print("Verified",k,flush=True)

def status(machine,n):
    day=f"DAY{n}"
    runs=aws("stepfunctions","list-executions","--state-machine-arn",machine,"--max-results","10","--no-paginate")
    for item in runs.get("executions",[]):
        run=aws("stepfunctions","describe-execution","--execution-arn",item["executionArn"])
        ev=json.loads(run.get("input","{}"))
        detail=ev.get("detail",{})
        if detail.get("bucket",{}).get("name")!=BUCKET or detail.get("object",{}).get("key")!=f"bronze/{day}/_manifest.json":continue
        print("Workflow",run["status"],run["executionArn"])
        if run["status"]=="RUNNING":return False
        check(run["status"]=="SUCCEEDED",str(run.get("error"))+" "+str(run.get("cause")))
        current=json.loads(read("audit/current.json"))
        report=current["history"][day]["summary"]
        print(json.dumps(report,indent=2))
        want={2:(20,14,"20376000.00"),3:(19,15,"22059000.00")}[n]
        check((report["production"],report["sales"],report["net_revenue_inr"])==want,"Unexpected totals")
        print("PASS",day,"| published Gold path",current["history"][day]["run"])
        return True
    return False

def main(mode,n):
    check(tf("lake_bucket")==BUCKET,"Unexpected Terraform bucket")
    machine=tf("state_machine_arn")
    check(machine.endswith(":stateMachine:abc-motors-dev-daily-load"),"Wrong workflow")
    identity=aws("sts","get-caller-identity")
    check(machine.split(":")[4]==identity["Account"],"Unexpected account")
    if mode=="status":
        if not status(machine,n): print("No completed matching event yet. Check Step Functions and the EventBridge DLQ.")
        return
    conf=aws("s3api","get-bucket-notification-configuration","--bucket",BUCKET)
    check(not set(conf).difference({"EventBridgeConfiguration"}),"Existing S3 notification destinations found. Merge them before applying.")
    current=json.loads(read("audit/current.json"))
    check(current["day"]==n-1,"Expected DAY"+str(n-1)+" to be current. Found DAY"+str(current["day"]))
    if mode=="preflight":
        prior=aws("stepfunctions","list-executions","--state-machine-arn",machine,"--status-filter","SUCCEEDED","--max-results","10","--no-paginate")
        check(prior.get("executions"),"Run the Step 17 Day 1 workflow test first.")
        print("PASS: ABC Motors bucket, account, previous batch, workflow and notification checks")
        return
    check("EventBridgeConfiguration" in conf,"EventBridge is not enabled")
    rule=aws("events","describe-rule","--name",RULE)
    targets=aws("events","list-targets-by-rule","--rule",RULE)["Targets"]
    check(rule["State"]=="ENABLED" and len(targets)==1 and targets[0]["Arn"]==machine,"Unexpected rule or target")
    pattern_tests(rule["EventPattern"])
    if mode=="check":return
    upload(n)
    for _ in range(12):
        time.sleep(5)
        if status(machine,n):return
    print("No successful event observed yet. Use status before any retry.")

if __name__=="__main__":
    import argparse
    parser=argparse.ArgumentParser()
    parser.add_argument("mode",choices=["preflight","check","upload","status"])
    parser.add_argument("day",type=int,choices=[2,3],default=2,nargs="?")
    a=parser.parse_args()
    main(a.mode,a.day)
