"""Independent three-batch ABC Motors audit. Reads local snapshots or AWS, writes local CSVs only."""
from pathlib import Path
from decimal import Decimal
from collections import Counter,defaultdict
import argparse,csv,io,json,hashlib,re,subprocess,datetime
import pyarrow.parquet as pq

ROOT=Path(__file__).resolve().parent.parent
def check(ok,msg):
    if not ok: raise ValueError(msg)

def aws(*args):
    return subprocess.check_output(['aws',*args,'--profile','abc-motors','--region','ap-southeast-2','--no-cli-pager','--output','json'])

def s3(k):
    return aws('s3','cp','s3://abc-motors-dev-lake-e3163c5d/'+k,'-','--only-show-errors')

def money(v):
    return Decimal(str(v))

def index(rows,prod):
    data={}
    for r in rows:
        if prod:
            k=(r['production_order_id'],r['vin'])
            v=(r['plant_code'],r['completion_date'],int(r['units_produced']),money(r['actual_hours']))
        else:
            k=(r['invoice_id'],int(r['invoice_line_no']))
            v=(r['invoice_date'],r['currency'],r['vin'],r['dealer_code'],int(r['units_sold']),
               money(r['gross_amount']),money(r['discount_amount']),money(r['net_sales_amount']))
            check(v[-3]-v[-2]==v[-1],f'Invoice arithmetic mismatch {k}')
        check(k not in data,f'Duplicate active key {k}')
        data[k]=v
    return data

def totals(data):
    out=defaultdict(lambda:[0,Decimal(0),Decimal(0),Decimal(0)])
    for v in data.values():
        t=out[v[:2]]
        t[0]+=1
        for i in range(1,4): t[i]+=v[i-4]
    return out

def audit(get,cloud=False):
    results={'batches':[],'cdc':[],'sales_by_date':[]}
    p,s={},{}
    current=json.loads(get('audit/current.json')) if cloud else {}
    if cloud: check(current['day']==3,'DAY3 has not committed')
    for n in (1,2,3):
        b='DAY'+str(n)
        run=current['history'][b]['run'] if cloud else b
        if cloud:
            check(re.fullmatch(b+r'/[0-9a-f]{32}',run),'Bad run ID')
            if n==3:check(current['gold']=='gold/'+run and current['silver']=='silver/'+run,'Inconsistent pointer')
        def table(layer,name):
            k=f'{layer}/{run}' if cloud else f'snapshots/{b}/{layer}'
            return pq.ParquetFile(io.BytesIO(get(k+"/"+name+".parquet"))).read(use_threads=False).to_pylist()
        manifest=json.loads(get(f'bronze/{b}/_manifest.json'))
        check(manifest['batch']==b,'Unexpected manifest')
        if cloud:
            digest=hashlib.sha256(json.dumps(manifest,sort_keys=True).encode()).hexdigest()
            check(digest==current['history'][b]['digest'],'Committed manifest changed')
        logs={a['source']:a for a in json.loads(get(f'audit/{run}/counts.json')) if a['batch']==b}
        check(len(logs)==len(manifest['files']) and (7<=len(logs)<=8 if n==1 else 2<=len(logs)<=7),'Source count mismatch')
        for name,digest in sorted(manifest['files'].items()):
            check(name=='quality_inspections.json' or re.fullmatch('[a-z0-9_]+[.]csv',name),'Bad source name')
            raw=get(f'bronze/{b}/{name}')
            check(hashlib.sha256(raw).hexdigest()==digest,'Bronze mismatch '+name)
            if name=='quality_inspections.json':
                events=json.loads(raw)
                a=logs['quality_inspections']
                check(len(events)==a['received']==a['INSERT'] and not a.get('REJECT'),'Inspection counts differ')
                results['cdc'].append(dict(batch=b,source=name,received=len(events),inserts=len(events),updates=0,deletes=0,rejected=0))
                continue
            rows=list(csv.DictReader(io.StringIO(raw.decode('utf-8-sig'))))
            a=logs[name[:-4]]
            ops=Counter(r.get('operation','INSERT') for r in rows)
            check(len(rows)==a['received'] and not a.get('REJECT') and all(ops[x]==a.get(x,0) for x in ('INSERT','UPDATE','DELETE')),b+' counts '+name)
            results['cdc'].append(dict(batch=b,source=name,received=len(rows),inserts=ops['INSERT'],updates=ops['UPDATE'],deletes=ops['DELETE'],rejected=a.get('REJECT',0)))
            for r in rows:
                op=r.get('operation','INSERT')
                if 'production_order_id' in r:
                    if n==1:
                        if r['status'].upper()!='COMPLETED':continue
                        r['completion_date']=r['actual_completion'][:10]
                    k=(r['production_order_id'],r['vin'])
                    data=p
                elif 'invoice_id' in r:
                    if n==1:r.update(units_sold=r['quantity'],gross_amount=r['gross_sales_amount'])
                    k=(r['invoice_id'],int(r['invoice_line_no']))
                    data=s
                else:continue
                check((op=='INSERT')==(k not in data),f'Invalid {op} for {k}')
                if op=='DELETE':del data[k]
                else:data[k]=r
        prods=[index(p.values(),True),index([r for r in table('silver','production') if not r['_deleted'] and r['status']=='COMPLETED'],True),index(table('gold','fact_production'),True)]
        sales=[index(s.values(),False),index([r for r in table('silver','sales') if not r['_deleted']],False),index(table('gold','fact_sales'),False)]
        check(prods[0]==prods[1]==prods[2],b+' production keys, completion, plant, units or hours differ')
        check(sales[0]==sales[1]==sales[2],b+' invoice keys, VIN, dealer, quantity, date, currency or amounts differ')
        groups=[totals(d) for d in sales]
        for k in sorted(groups[0]):
            entry=dict(batch=b,invoice_date=k[0],currency=k[1])
            for layer,g in zip(('source','silver','gold'),groups):
                for col,v in zip(('lines','gross','discount','net'),g[k]):
                    entry[layer+'_'+col]=v
            results['sales_by_date'].append(entry)
        summary=dict(batch=b,source_completed=len(p),silver_completed=len(prods[1]),gold_completed=len(prods[2]),
                     source_sales=len(s),silver_sales=len(sales[1]),gold_sales=len(sales[2]),
                     net_inr=sum(v[-1] for v in sales[2].values()),status='PASS')
        results['batches'].append(summary)
        print(b,'PASS | completed',len(p),'| active sales',len(s),'| INR',summary['net_inr'])
    if cloud:check(json.loads(get('audit/current.json'))==current,'Snapshot changed during verification')
    return results

def main():
    parser=argparse.ArgumentParser()
    parser.add_argument('mode',choices=['local','aws'])
    mode=parser.parse_args().mode
    cloud=mode=='aws'
    result=audit(s3 if cloud else lambda k:(ROOT/'lake'/k).read_bytes(),cloud)
    out=ROOT/'evidence'/(mode+'-'+datetime.datetime.now().strftime('%Y%m%d-%H%M%S-%f'))
    out.mkdir(parents=True)
    for name,rows in result.items():
        with (out/(name+'.csv')).open('w',encoding='utf-8',newline='') as f:
            w=csv.DictWriter(f,fieldnames=list(rows[0]))
            w.writeheader()
            w.writerows(rows)
    print('Evidence:',out)

if __name__=='__main__':main()
