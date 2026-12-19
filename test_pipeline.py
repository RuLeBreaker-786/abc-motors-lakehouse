import json,shutil,tempfile,unittest
from pathlib import Path
import pyarrow.parquet as pq
from pipeline import run,ROOT

class TestPipeline(unittest.TestCase):
    def setUp(self):
        tmp=tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root=Path(tmp.name)
        shutil.copytree(ROOT/"input",self.root/"input")

    def test_snapshot_and_changes(self):
        for day,known in [(1,0),(2,3),(3,4)]:
            result=run(day,self.root)
            self.assertEqual(result["known_quality"],known)
            folder=self.root/"lake"/"snapshots"/f"DAY{day}"
            self.assertEqual(len(list((folder/"gold").glob("*.parquet"))),7)
            self.assertEqual(pq.read_table(folder/"silver/production.parquet").num_rows,20)
            prod=pq.read_table(folder/"gold/fact_production.parquet").to_pylist()
            sales=pq.read_table(folder/"gold/fact_sales.parquet").to_pylist()
            self.assertEqual(len(prod),result["production"])
            self.assertEqual(len(sales),result["sales"])
            self.assertEqual(str(sum(r["net_sales_amount"] for r in sales)),result["net_revenue_inr"])
        self.assertEqual(result["known_defects"],5)
        self.assertFalse({"INV00008","INV00010"} & {r["invoice_id"] for r in sales})
        self.assertNotIn("PO00018",{r["production_order_id"] for r in prod})
        self.assertEqual(next(r["actual_hours"] for r in prod if r["production_order_id"]=="PO00020"),18.6)
        before=(folder/"gold/fact_sales.parquet").read_bytes()
        run(2,self.root)
        self.assertEqual(before,(folder/"gold/fact_sales.parquet").read_bytes())

    def test_quarantine(self):
        p=self.root/"input/DAY1/dealer_sales.csv"
        lines=p.read_text().splitlines()
        p.write_text("\n".join(lines+[lines[1],lines[2].replace("SYNTHCAR","X")])+"\n")
        with self.assertRaises(ValueError):
            run(1,self.root)
        bad=json.loads((self.root/"lake/quarantine/DAY1/rejected.json").read_text())
        self.assertEqual({r["reason"] for r in bad},{"DUPLICATE_OR_SUPERSEDED","INVALID_VIN"})
        self.assertFalse((self.root/"lake/snapshots/DAY1").exists())
