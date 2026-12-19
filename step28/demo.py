"""Offline inspection exercises. All writes are temporary."""
import json,sys,shutil,tempfile
from pathlib import Path
import pyarrow.parquet as pq
HERE=Path(__file__).resolve().parent
ROOT=HERE.parent
sys.path.insert(0,str((HERE/'files' if (HERE/'files').exists() else ROOT)/'abc-cloud/src'))
import core
def demo():
    with tempfile.TemporaryDirectory() as temp:
        work=Path(temp)
        shutil.copytree(ROOT/'input',work/'input')
        file=work/'input/DAY1/quality_inspections.json'
        shutil.copyfile(HERE/file.name,file)
        events=json.loads(file.read_bytes())
        state=None
        for n in [1,2,3]:
            state,audit,bad=core.transform(work,n,state)
            core.require(not bad,bad)
            gold=core.build_gold(state)
            for name,rows in [('quality_inspections',list(state['quality_inspections'].values())),('fact_production',gold['fact_production'])]:
                core.publish(work/name,rows)
            def read(t): return pq.ParquetFile(work/(t+'.parquet')).read(use_threads=False).to_pylist()
            prod=read('fact_production')
            core.require(len(read('quality_inspections'))==4,'Missing Silver detail')
            core.require((len(prod),len(gold['fact_sales']),sum(r['net_sales_amount'] for r in gold['fact_sales']))==core.EXPECTED[n],'Baseline mismatch')
            a,b,c=[next(r for r in prod if r['production_order_id']==k) for k in ('PO00001','PO00002','PO00003')]
            core.require((a['defect_count'],a['primary_defect_code'],a['rework_hours'],a['first_pass_flag'])==(3,'PAINT',2,0),'Wrong aggregation')
            core.require(b['first_pass_flag']==1 and b['defect_key']==0 and c['first_pass_flag'] is None and c['defect_key']==-1,'Unknown or pass mismatch')
            print('SYNTHETIC DAY'+str(n),'| inspections 4 | production',len(prod),'| sales',len(gold['fact_sales']))
        print('PO00001: 3 inspections -> 1 fact | 3 defects | PAINT | 2.0 rework hours | first pass 0')
        print('PO00002: first pass 1 | PO00003: unknown')
        folder=work/'negative'/'DAY1'
        folder.mkdir(parents=True)
        events.extend([events[0],dict(events[0],inspection_id='MISMATCH',vin='SYNTHCAR000000002'),
                       dict(events[3],inspection_id='REWORK',production_order_id='PO00003',vin='SYNTHCAR000000003',rework_hours=1)])
        (folder/file.name).write_text(json.dumps(events))
        state.pop('quality_inspections')
        bad=[]
        core.ingest_inspections(folder,state,[],bad)
        core.require({r['reason'] for r in bad}=={'DUPLICATE_INSPECTION','ORDER_VIN_MISMATCH'},bad)
        core.require(core.inspection_rollups(state)[('PO00003','SYNTHCAR000000003')]['first_pass_flag']==0,'Rework counted as pass')
        print('PASS: duplicate and mismatched inspections rejected, rework check passed.')
if __name__=='__main__':demo()
