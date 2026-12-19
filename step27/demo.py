"""Exercise the cloud transformation code with temporary input and Parquet only."""
import sys,tempfile,shutil,csv
from pathlib import Path
import pyarrow.parquet as pq
HERE=Path(__file__).resolve().parent
ROOT=HERE.parent
sys.path.insert(0,str((HERE/"files" if (HERE/"files").is_dir() else ROOT)/"abc-cloud/src"))
import core

def delay(root,master,col,value):
    p=root/'input/DAY1'/f'{master}.csv'
    with p.open(encoding='utf-8-sig',newline='') as f:
        reader=csv.DictReader(f)
        rows=list(reader)
    core.require(sum(r[col]==value for r in rows)==1,'Missing test fixture')
    for target,late in ((p,False),(root/'input/DAY2'/p.name,True)):
        with target.open('w',newline='',encoding='utf-8') as f:
            w=csv.DictWriter(f,fieldnames=reader.fieldnames)
            w.writeheader()
            w.writerows(r for r in rows if (r[col]==value)==late)

def exercise(root):
    state=None
    for n in [1,2,3]:
        state,audit,bad=core.transform(root,n,state)
        core.require(not bad,bad)
        gold=core.build_gold(state)
        folder=root/'out'/str(n)
        for name,rows in gold.items():core.publish(folder/name,rows)
        def read(name):
            return pq.ParquetFile(folder/(name+'.parquet')).read(use_threads=False).to_pylist()
        sales=read('fact_sales')
        idx={r['invoice_id']:r for r in sales}
        dealers={r['dealer_key']:r['dealer_name'] for r in read('dim_dealer')}
        refs=[r for r in sales if r['dealer_code']=='DL03']
        unknown=sum(r['dealer_key']==-1 for r in sales)
        total=sum(r['net_sales_amount'] for r in sales)
        core.require((len(read('fact_production')),len(sales),total)==core.EXPECTED[n],'KPI mismatch')
        core.require(len(idx)==len(sales) and unknown==(4 if n==1 else 0),'Duplicated or lost sale')
        core.require(('INV00008' in idx)==(n==1),'Incorrect cancellation')
        core.require(all(r['dealer_key']==(-1 if n==1 else core.key('DL03')) for r in refs),'Backfill mismatch')
        name=dealers[idx['INV00002']['dealer_key']]
        core.require(name==('Unknown' if n==1 else 'Capital Cars Delhi'),'Wrong dealer')
        print(f'DAY{n} | INV00002: {name} | unresolved sales: {unknown} | active sales: {len(sales)} | INR {total:,.2f}')

if __name__=='__main__':
    with tempfile.TemporaryDirectory() as tmp:
        root=Path(tmp)
        shutil.copytree(ROOT/'input',root/'input')
        delay(root,'dealer_master','dealer_code','DL03')
        exercise(root)
    print('PASS: late dealer resolved, cancellation preserved, all totals verified.')
