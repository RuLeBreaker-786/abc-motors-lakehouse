"""ABC Motors practice only. Uses the AWS CLI. No additional Python packages."""
from pathlib import Path
import argparse, hashlib, json, re, subprocess, time, uuid
from decimal import Decimal

ROOT=Path(__file__).resolve().parent.parent
LAKE='abc-motors-dev-lake-e3163c5d'
PREFIX='abc-motors-dev-'
TABLE=PREFIX+'pipeline-lock'
SUFFIXES='lambda-errors lambda-throttles workflow-failed workflow-timeout event-delivery dlq-backlog'.split()
EXPECTED='Expected bronze/DAY1, DAY2 or DAY3 manifest'

def check(ok,message):
    if not ok:
        raise SystemExit(message)

def tf(name):
    return subprocess.check_output(['terraform','-chdir='+str(ROOT/'infra'/'terraform'),'output','-raw',name],text=True).strip()

def aws(*args,raw=False):
    cmd=['aws',*args,'--region','ap-southeast-2','--profile','abc-motors','--no-cli-pager','--output','json']
    p=subprocess.run(cmd,stdout=subprocess.PIPE)
    check(p.returncode==0,'AWS command failed. Inspect the error above.')
    return p.stdout if raw else json.loads(p.stdout or b'{}')

def read(k):
    return aws('s3','cp','s3://'+LAKE+'/'+k,'-','--only-show-errors',raw=True)

def snapshot():
    raw=read('audit/current.json')
    state=json.loads(raw)
    check(state['day']==3,'Stop: DAY3 must be committed.')
    item=state['history']['DAY3']
    run=item['run']
    check(re.fullmatch('DAY3/[0-9a-f]{32}',run) and state['gold']=='gold/'+run,'Unexpected snapshot path')
    s=item['summary']
    check((s['production'],s['sales'],Decimal(s['net_revenue_inr']))==(19,15,22059000),'DAY3 reconciliation mismatch')
    hashes={'pointer':hashlib.sha256(raw).hexdigest()}
    for t in 'dim_date dim_vehicle dim_plant dim_dealer dim_defect fact_production fact_sales'.split():
        hashes[t]=hashlib.sha256(read(state['gold']+'/'+t+'.parquet')).hexdigest()
    return hashes

def no_lock():
    r=aws('dynamodb','scan','--table-name',TABLE,'--consistent-read','--select','COUNT')
    check(r['Count']==0,'Lock table is not empty. Wait for the current execution to finish. Do not delete the lock.')

def alarms():
    found=aws('cloudwatch','describe-alarms','--alarm-names',*[PREFIX+s for s in SUFFIXES])['MetricAlarms']
    for a in found:
        print(a['AlarmName'],a['StateValue'])
    check({a['AlarmName'] for a in found}=={PREFIX+s for s in SUFFIXES},'Expected six ABC Motors alarms. Check Step 23.')

def execute(machine,key,kind):
    name='practice-'+kind+'-'+uuid.uuid4().hex[:12]
    # A file avoids shell quoting issues on Windows.
    import tempfile
    with tempfile.TemporaryDirectory() as d:
        p=Path(d)/'event.json'
        p.write_text(json.dumps({'manifest_key':key}),encoding='ascii')
        arn=aws('stepfunctions','start-execution','--state-machine-arn',machine,'--name',name,'--input','file://'+str(p))['executionArn']
    print(name,flush=True)
    end=time.monotonic()+240
    while time.monotonic()<end:
        r=aws('stepfunctions','describe-execution','--execution-arn',arn)
        if r['status']!='RUNNING':
            print(kind,r['status'],r.get('error',''))
            return r
        time.sleep(4)
    raise SystemExit('Still running. Inspect Step Functions before attempting another execution.')

def failures():
    return {o['Key'] for o in aws('s3api','list-objects-v2','--bucket',LAKE,'--prefix','audit/failures/').get('Contents',[])}

def main(mode):
    account=aws('sts','get-caller-identity')['Account']
    machine=tf('state_machine_arn')
    check(machine==f'arn:aws:states:ap-southeast-2:{account}:stateMachine:{PREFIX}daily-load' and tf('lake_bucket')==LAKE and tf('dynamodb_lock_table')==TABLE,'Unexpected Terraform outputs or account')
    if mode=='alarms':
        alarms()
        return
    fn=aws('lambda','get-function-configuration','--function-name',PREFIX+'processor','--query','Environment.Variables.LAKE_BUCKET')
    check(fn==LAKE,'Wrong Lambda bucket')
    before=snapshot()
    no_lock()
    print('PASS: DAY3 totals, seven readable Gold files, ABC Motors account and empty lock table.')
    if mode=='preflight': return
    alarms()
    old=failures()
    failed=execute(machine,'bronze/INVALID_TEST/_manifest.json','failure')
    check(failed['status']=='FAILED' and failed.get('error')=='ProcessorFailed' and EXPECTED in failed.get('cause',''),'Unexpected workflow outcome. Inspect the execution history.')
    no_lock()
    check(before==snapshot(),'Snapshot changed during failure test.')
    evidence=[k for k in sorted(failures()-old) if json.loads(read(k)).get('error')==EXPECTED]
    check(evidence,'Expected a new invalid-manifest failure record.')
    print('Failure confirmed:',evidence[-1])
    replay=execute(machine,'bronze/DAY2/_manifest.json','replay')
    check(replay['status']=='SUCCEEDED' and json.loads(replay['output'])=={'status':'REPLAY','batch':'DAY2','current_day':3},'Expected DAY2 replay with DAY3 still current.')
    no_lock()
    check(before==snapshot(),'Committed state or Gold contents changed.')
    print('PASS: expected failure recorded, lock released, DAY2 replayed, DAY3 pointer and seven Gold files unchanged.')

if __name__=='__main__':
    parser=argparse.ArgumentParser()
    parser.add_argument('mode',choices=['preflight','alarms','drill'])
    main(parser.parse_args().mode)
