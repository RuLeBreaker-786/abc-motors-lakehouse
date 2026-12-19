# Five-minute panel walkthrough

1. **0–1 minute.** Explain the business question. How many vehicles were manufactured and sold, what revenue remained after corrections, and which vehicles are unsold? Show the two fact grains and the shared date and vehicle dimensions. Plant and defect classify production. Dealer classifies sales.
2. **1–2 minutes.** Trace PO00020. Day 1 retains it in Silver as in progress. Day 2 completes it with 17.1 hours. Day 3 corrects it to 18.6 hours. Show INV00008 as a cancelled invoice kept in Silver and excluded from active sales.
3. **2–3 minutes.** Show the manifest trigger, execution graph and audit/current.json. Explain that the lock serializes the writers while the batch sequence check rejects skipped days. A lock alone cannot guarantee arrival order.
4. **3–4 minutes.** Show the three CSV audit reports and Athena results. Compare 19 completed vehicles, 15 active invoices and INR 22,059,000. Show the four unsold VINs and explain the fixed 17 December 2026 aging date.
5. **4–5 minutes.** Show the recorded invalid-manifest failure and successful replay if available. Explain the difference between EventBridge delivery failure and Lambda processing failure. State clearly which evidence came from local testing and which came from AWS.

## Scope and gaps

- The solution handles the eleven supplied CSVs. Three batch names and expected sample totals are embedded in code. Day 1 has no explicit processing timestamp. Avoid inventing one.
- Fact production uses order plus VIN. Sales uses invoice plus line per the supplied CDC notes, with a VIN consistency check.
- The supplied files contain INR only. The processor rejects other currencies. No FX service or live database capture is deployed.
- Day 1 inspection events and a detailed defect catalog were absent. The processor uses supplied incremental summaries. Optional inspection JSON aggregation is demonstrated with isolated synthetic examples in step28. The original batches use only supplied summaries. Defect category, severity and description remain missing. Only four of 19 final production facts have a known first-pass flag. One of those four passed. Report 25% only for that subset. Five defects and 7.5 rework hours are known.
- Missing dealer, plant and vehicle references use temporary key -1. A later batch can add missing master rows and rebuild Gold. Missing model details use Unknown. This is limited to the three supplied batch slots and insert-only master deltas. Schema evolution is limited to the known input variants. Row validation failure blocks that snapshot. There is no general schema registry.
- The group-by-date reconciliation in this package runs separately after publication. The warehouse is rebuilt as snapshot files after Silver changes. Athena targets the prepared DAY3 copy, so later snapshots would require republishing.
- The invalid-manifest drill verifies processing failure and recovery. It does not simulate EventBridge delivery failure, lock contention or alarm notifications. Console alarms have no email subscription.
