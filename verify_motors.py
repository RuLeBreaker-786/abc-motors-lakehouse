"""Independent acceptance check for the supplied ABC Motors 3-day ZIP.
Run with Python 3.10+ using python verify_motors.py "Car Manufacturing Use cases.zip"
Reads the ZIP without modification. No AWS or third-party packages required.
"""
import csv, io, re, sys, zipfile
from collections import Counter
from decimal import Decimal
from datetime import date
from pathlib import Path

def check(condition, detail):
    if not condition:
        raise ValueError(detail)

def verify(z):
    def read(day, name, keys):
        suffix = f"Source Files Day {day}/{name}.csv"
        path, = [f for f in z.namelist() if f.endswith(suffix)]
        rows = list(csv.DictReader(io.StringIO(z.read(path).decode("utf-8-sig"))))
        result = {}
        for r in rows:
            key = tuple(r[k] for k in keys.split())
            check(all(key) and key not in result, (name, "missing or duplicate key", key))
            result[key] = r
        print(f"{name:<36} {len(rows):>3} rows, {sum(v=='' for r in rows for v in r.values())} blanks")
        return result

    def master(name, key):
        return {k[0]: v for k,v in read(1, name, key).items()}

    calendar = master("calendar", "full_date")
    models = master("model_catalog", "model_code")
    plants = master("plant_master", "plant_code")
    dealers = master("dealer_master", "dealer_code")
    cars = master("vehicle_master", "vin")
    for vin, v in cars.items():
        check(re.fullmatch("[A-HJ-NPR-Z0-9]{17}",vin) and v["model_code"] in models, vin)
    pk = "production_order_id vin"
    sk = "invoice_id invoice_line_no"
    orders = read(1, "production_orders_cdc", pk)
    sales = read(1, "dealer_sales", sk)
    for k,r in orders.items():
        check(r["plant_code"] in plants and r["vin"] in cars, k)
    prod = {k:dict(r,completion_date=r["actual_completion"][:10]) for k,r in orders.items()
            if r["status"]=="Completed"}
    for r in sales.values():
        r["units_sold"] = r["quantity"]
        r["gross_amount"] = r["gross_sales_amount"]

    def validate(r, kind):
        check(r["vin"] in cars, r)
        if kind=="production":
            check(r["plant_code"] in plants and r["completion_date"] in calendar, r)
        else:
            check(r["dealer_code"] in dealers and r["invoice_date"] in calendar, r)
            check(r["currency"]=="INR" and Decimal(r["gross_amount"])-Decimal(r["discount_amount"])==
                  Decimal(r["net_sales_amount"]), r)
    for day in (1,2,3):
        if day>1:
            for kind, table, key in [("production",prod,pk),("sales",sales,sk)]:
                changes=read(day,f"fact_{kind}_day{day}_incremental",key)
                print(dict(Counter(r["operation"] for r in changes.values())))
                for k,r in changes.items():
                    validate(r,kind)
                    op=r["operation"]
                    check(op in ("INSERT","UPDATE","DELETE") and (k in table)==(op!="INSERT"), (op,k))
                    if k in table:
                        check(table[k]["vin"]==r["vin"], k)
                    if op=="DELETE":
                        del table[k]
                    else:
                        table[k]=r
        for r in prod.values(): validate(r,"production")
        for r in sales.values(): validate(r,"sales")
        done={r["vin"]:date.fromisoformat(r["completion_date"]) for r in prod.values()}
        sold={r["vin"] for r in sales.values()}
        check(sold<=done.keys() and len(done)==len(prod) and len(sold)==len(sales), "Check VIN relationships")
        days=[(date.fromisoformat(r["invoice_date"])-done[r["vin"]]).days for r in sales.values()]
        check(min(days)>=0, "Sale before completion")
        known=[r for r in prod.values() if r.get("first_pass_flag") in ("0","1")]
        print(f"DAY {day} | completed {len(prod)} | active sales {len(sales)} | unsold {len(done.keys()-sold)}")
        print("INR net",sum(Decimal(r["net_sales_amount"]) for r in sales.values()),
              "| hours",sum(Decimal(r["actual_hours"]) for r in prod.values()),
              "| mean calendar days",round(sum(days)/len(days),2))
        print("Known first-pass flags",len(known),"| known defects",sum(int(r["defect_count"]) for r in known))
        print("Active invoices",", ".join(sorted(k[0] for k in sales)))
    print("Day 3 README says 14 active sales. Check the computed count against the actual operations.")

if __name__=="__main__":
    with zipfile.ZipFile(Path(sys.argv[1] if len(sys.argv)>1 else "Car Manufacturing Use cases.zip")) as archive:
        verify(archive)
