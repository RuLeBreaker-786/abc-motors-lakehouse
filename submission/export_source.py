"""Create a review archive using explicit project filenames. Does not run Git or contact AWS."""
from pathlib import Path
import re, zipfile, datetime
root=Path(__file__).resolve().parent.parent
paths='''pipeline.py test_pipeline.py verify_motors.py requirements.txt
abc-cloud/src/core.py abc-cloud/src/handler.py abc-cloud/test_cloud.py abc-cloud/package.py
events/batch.py analytics/catalog.py analytics/abc-analytics.tf monitoring/check.py
submission/README.md submission/PANEL.md submission/reconcile.py submission/test_reconcile.py submission/export_source.py'''.split()
paths += ['step28/demo.py','step28/README.md','step28/quality_inspections.json']
paths += ['step27/demo.py','step27/README.md']
paths += ['analytics/sql/'+s+'.sql' for s in ['01_reconcile','02_production','03_sales','04_quality','05_inventory']]
paths += ['infra/terraform/'+s+'.tf' for s in 'main variables iam s3 outputs lambda dynamodb abc-workflow abc-events abc-monitoring'.split()]
paths += ['input/DAY1/'+s+'.csv' for s in 'calendar dealer_master dealer_sales model_catalog plant_master production_orders_cdc vehicle_master'.split()]
paths += [f'input/DAY{n}/fact_{t}_day{n}_incremental.csv' for n in (2,3) for t in ('sales','production')]
if (root/'infra/terraform/.terraform.lock.hcl').exists():paths.append('infra/terraform/.terraform.lock.hcl')
files={}
for name in paths:
    f=root/name
    if not f.is_file() or root not in f.resolve().parents:raise SystemExit('Check project file '+name)
    raw=f.read_bytes()
    if re.search(rb'(?:AKIA|ASIA)[A-Z0-9]{16}|-----BEGIN [A-Z ]*PRIVATE KEY-----|(?im:^\s*(?:aws_)?(?:access_key|secret_key|secret_access_key|session_token)\s*=)',raw):
        raise SystemExit('Review possible credential in '+name)
    files[name]=raw
files['README.md']=files['submission/README.md']
files['.gitignore']=b'.venv/\n.terraform/\n*.tfstate*\n*.tfplan\n*.tfvars*\n*.zip\n.env*\n__pycache__/\nevidence/\nlake/\nabc-cloud/build/\n'
out=root/('ABC-Motors-Review-'+datetime.datetime.now().strftime('%Y%m%d-%H%M%S-%f')+'.zip')
with zipfile.ZipFile(out,'x',zipfile.ZIP_DEFLATED) as z:
    for name,data in files.items():z.writestr(name,data)
print('Review archive:',out)
print('Includes supplied synthetic CSVs. Review file contents and sharing permission before distributing.')
