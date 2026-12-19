# ABC Motors | Manufacturing and sales warehouse

This practice build processes the supplied three CSV batches, preserves prior versions and reports on the final committed Day 3 warehouse. Day 1 contains 20 orders. Only 18 are complete. Days 2 and 3 carry dated corrections and cancellations for October and November transactions.

## Data flow

S3 stores the source CSVs and a manifest uploaded last. EventBridge matches that object and starts a Standard Step Functions workflow. The workflow conditionally acquires the DynamoDB lock and invokes Lambda. The function reads the previous Silver state, updates business keys, preserves soft deletes and builds a new Parquet snapshot. A conditional S3 write publishes audit/current.json after read-back and sample checks. The workflow attempts to release the lock on success and caught Lambda errors. The EventBridge dead-letter queue captures delivery failures. A separate publication command registers table-specific copies of the final snapshot through Terraform, Glue and Athena.

## Reproduce locally

Use a fresh Windows PowerShell terminal at the repository root with Python 3.11 or 3.12. The input folder must contain the supplied synthetic CSVs under DAY1, DAY2 and DAY3.

~~~powershell
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
.\.venv\Scripts\python.exe pipeline.py 1
.\.venv\Scripts\python.exe pipeline.py 2
.\.venv\Scripts\python.exe pipeline.py 3
.\.venv\Scripts\python.exe -m unittest -v
.\.venv\Scripts\python.exe submission\reconcile.py local
.\.venv\Scripts\python.exe submission\test_reconcile.py
~~~

The local lab reconstructs each snapshot from Bronze. The cloud handler reads the prior Silver snapshot. The independent audit applies the original source operations and checks completed order/VIN pairs, active invoice lines and amounts across all three layers. The source counts tabulate accepted batches. Failed attempts are logged separately. The audit is a post-load check.

| Batch | Completed | Active invoice lines | Net INR | Unsold |
|---|---:|---:|---:|---:|
| DAY1 | 18 | 13 | 18,478,500 | 5 |
| DAY2 | 20 | 14 | 20,376,000 | 6 |
| DAY3 | 19 | 15 | 22,059,000 | 4 |

The DAY3 source note says 14 active sales. Starting with 14, adding two and cancelling one yields 15. The update to INV00014 changes its discount only.

## Cloud reproduction boundaries

This is a practice deployment tied to one environment. The project uses AWS CLI profiles abc-motors and abc-motors-terraform in Sydney. Replace the environment-specific bucket checks in the helpers for a new deployment. Build Lambda artifacts with python abc-cloud/package.py --layer. The source export excludes state, generated Lambda packages, saved plans and generated snapshot variables. Provision the base infrastructure before analytics. For a fresh deployment keep the analytics Terraform file outside infra/terraform until analytics/catalog.py prepare generates the snapshot settings. Upload CSVs first and their manifest last, in DAY1 through DAY3 order, waiting for each commit. Verify all three commits before publishing analytics.

On the original configured project, run submission/reconcile.py aws with the virtual environment to read S3. Run analytics/catalog.py query to check the separate Athena publication. CloudWatch alarm states and the controlled failure test are separate evidence. The drill intentionally creates a real failed execution.

See submission/PANEL.md for the demo and scope.
