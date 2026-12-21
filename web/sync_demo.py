"""Publish the existing Spark/Hive artifacts into the web application bundle.
Run at repo root: python web/sync_demo.py docs/results
For a fresh validated pipeline run: python web/sync_demo.py artifacts
"""
import csv
import json
import shutil
import sys
from pathlib import Path

OUT = Path(__file__).resolve().parent / "demo"
FILES = ("01_best_sellers", "02_monthly_sales", "03_repeat_customer_frequency", "basket_rules", "segments", "model_metrics", "quality", "manifest")
def sync(source):
    OUT.mkdir(exist_ok=True)
    for name in FILES:
        shutil.copyfile(source / (name + ".json"), OUT / (name + ".json"))
    lines = (source / "hive-results.tsv").read_text(encoding="utf-8").splitlines()
    for header, name, numeric in (
        ("stock_code\tdescription\tsales_gbp", "top_revenue", {"sales_gbp":float}),
        ("country\tknown_customers\tinvoices\tsales_gbp", "country_sales", {"known_customers":int,"invoices":int,"sales_gbp":float}),
        ("basket_size\tinvoices", "basket_sizes", {"invoices":int}),
    ):
        idx=lines.index(header)
        table = [header]
        for line in lines[idx+1:]:
            if len(line.split("\t")) != len(header.split("\t")):
                break
            table.append(line)
        rows=list(csv.DictReader(table,delimiter="\t"))
        rows=[{k:numeric[k](v) if k in numeric else v for k,v in r.items()} for r in rows]
        (OUT/(name+".json")).write_text(json.dumps(rows,indent=2,ensure_ascii=False)+"\n",encoding="utf-8")
if __name__=="__main__":
    sync(Path(sys.argv[1] if len(sys.argv)>1 else "docs/results"))
