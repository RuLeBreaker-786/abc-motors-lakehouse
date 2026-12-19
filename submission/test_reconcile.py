import unittest, json, hashlib, io
import pyarrow as pa
import pyarrow.parquet as pq
from reconcile import ROOT, audit, Decimal

def local(key):
    return (ROOT/'lake'/key).read_bytes()

class TestAudit(unittest.TestCase):
    def test_reference(self):
        result=audit(local)
        self.assertEqual([r['net_inr'] for r in result['batches']],[Decimal('18478500'),Decimal('20376000'),Decimal('22059000')])
        self.assertEqual(len(result['sales_by_date']),30)

    def test_cloud_paths(self):
        simulated={}
        state=dict(day=3,history={})
        for n in range(1,4):
            b='DAY'+str(n)
            run=b+'/'+'f'*32
            manifest=json.loads(local(f'bronze/{b}/_manifest.json'))
            state['history'][b]=dict(run=run,digest=hashlib.sha256(json.dumps(manifest,sort_keys=True).encode()).hexdigest())
            simulated[f'audit/{run}/counts.json']=local(f'audit/{b}/counts.json')
            for layer in ['silver','gold']:
                state[layer]=layer+'/'+run
                for name in ['production','sales']:
                    f=('fact_' if layer=='gold' else '')+name+'.parquet'
                    simulated[layer+'/'+run+'/'+f]=local(f'snapshots/{b}/{layer}/{f}')
        simulated['audit/current.json']=json.dumps(state).encode()
        result=audit(lambda k:simulated[k] if k in simulated else local(k),True)
        self.assertEqual(result['batches'][-1]['net_inr'],Decimal('22059000'))

    def test_same_total_wrong_date(self):
        def wrong(key):
            if key!='snapshots/DAY3/gold/fact_sales.parquet':return local(key)
            t=pq.ParquetFile(io.BytesIO(local(key))).read(use_threads=False)
            rows=t.to_pylist()
            rows[0]['invoice_date']='2026-12-01'
            out=io.BytesIO()
            pq.write_table(pa.Table.from_pylist(rows,schema=t.schema),out)
            return out.getvalue()
        with self.assertRaisesRegex(ValueError,'invoice keys'):
            audit(wrong)
if __name__=='__main__':unittest.main()
