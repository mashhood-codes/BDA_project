"""Bounded transaction analysis for uploaded shop CSVs; benchmark comes from Spark exports."""
import csv
import io
import json
import math
import re
from collections import Counter, defaultdict
from itertools import combinations
from datetime import datetime
from decimal import Decimal, InvalidOperation
from pathlib import Path

ROOT = Path(__file__).resolve().parent
MAX_ROWS = 100_000

def benchmark():
    def read(name):
        return json.loads((ROOT / "demo" / (name + ".json")).read_text(encoding="utf-8"))
    return {
        "name": "UCI Online Retail II", "benchmark": True,
        "monthly": read("02_monthly_sales"), "products": read("01_best_sellers"),
        "frequency": read("03_repeat_customer_frequency"), "segments": read("segments"),
        "metrics": read("model_metrics"), "rules": read("basket_rules")["rules"],
        "quality": read("quality"), "manifest": read("manifest"),
        "countries": read("country_sales"), "basket_bands": [], "basket_sizes": read("basket_sizes"),
        "top_revenue": read("top_revenue"), "weekdays": [],
    }

DEMO = benchmark()

ALIASES = {
    "invoice": ["invoice", "invoiceno", "invoiceid", "orderid"],
    "stock_code": ["stockcode", "sku", "productid"],
    "description": ["description", "productname", "product"],
    "quantity": ["quantity", "units", "qty"],
    "invoice_date": ["invoicedate", "date", "orderdate"],
    "unit_price": ["unitprice", "price"],
    "customer_id": ["customerid", "customer"],
    "country": ["country"],
}

def normalized(s):
    return re.sub(r"[^a-z0-9]", "", s.lower())

def parse_date(value):
    try:
        return datetime.fromisoformat(value)
    except ValueError:
        for fmt in ("%m/%d/%Y %H:%M", "%m/%d/%Y", "%d/%m/%Y %H:%M", "%d/%m/%Y"):
            try:
                return datetime.strptime(value, fmt)
            except ValueError:
                pass
    raise ValueError("invalid date")

def analyze_csv(raw, filename):
    """Read <= 100k CSV rows, treat sales as positive GBP merchandise lines.
    No raw invoices, customer IDs or personal data are retained in the database.
    """
    reader = csv.DictReader(io.StringIO(raw.decode("utf-8-sig"), newline=""))
    if not reader.fieldnames:
        raise ValueError("CSV has no header.")
    columns = {normalized(n): n for n in reader.fieldnames if n}
    mapping = {field: next((columns[x] for x in aliases if x in columns), None)
               for field, aliases in ALIASES.items()}
    required = ("invoice", "stock_code", "quantity", "invoice_date", "unit_price")
    missing = [f for f in required if not mapping[f]]
    if missing:
        raise ValueError("Missing columns: " + ", ".join(missing))
    months, products, countries, weekdays = {}, {}, {}, {}
    orders = {}
    seen = set()
    quality = Counter()
    for i, raw in enumerate(reader, start=1):
        if i > MAX_ROWS:
            raise ValueError(f"Upload is limited to {MAX_ROWS:,} rows. Use the Spark pipeline for larger files.")
        quality["raw_invoice_lines"] += 1
        row = {k: (raw.get(v, "") or "").strip() if v else "" for k, v in mapping.items()}
        if row["invoice"].upper().startswith("C"):
            quality["cancellation"] += 1
            continue
        try:
            date = parse_date(row["invoice_date"])
            qty = int(row["quantity"])
            price = Decimal(row["unit_price"])
            if not price.is_finite() or not (0 < price <= 1_000_000) or not (0 < qty <= 1_000_000):
                raise ValueError()
            if not row["invoice"] or not row["stock_code"] or len(row["stock_code"]) > 100:
                raise ValueError()
            if not 1900 <= date.year <= 2100:
                raise ValueError()
        except (ValueError, InvalidOperation, OverflowError):
            quality["invalid_or_adjustment"] += 1
            continue
        sku = row["stock_code"].upper()
        country = row["country"][:100] or "Unknown"
        customer = row["customer_id"]
        key = (row["invoice"], sku, row["description"], qty, date, price, customer, country)
        if key in seen:
            quality["duplicates"] += 1
            continue
        seen.add(key)
        value = price * qty
        month = date.strftime("%Y-%m")
        quality["sale"] += 1
        if not customer:
            quality["missing_customer"] += 1
        for bucket, name in ((months, month), (countries, country), (weekdays, date.strftime("%A"))):
            x = bucket.setdefault(name, {"sales_gbp": Decimal(0), "units": 0, "orders": set()})
            x["sales_gbp"] += value
            x["units"] += qty
            x["orders"].add(row["invoice"])
        product = products.setdefault(sku, {"stock_code": sku, "description": row["description"][:200] or sku,
                                           "units": 0, "sales_gbp": Decimal(0)})
        product["units"] += qty
        product["sales_gbp"] += value
        order = orders.setdefault(row["invoice"], {"customers": set(), "value": Decimal(0), "items": set(), "date": date.date()})
        if customer:
            order["customers"].add(customer)
        order["value"] += value
        order["items"].add(sku)
        order["date"] = min(order["date"],date.date())
    if not orders:
        raise ValueError("No eligible positive sales found.")
    customer_orders = Counter()
    customer_stats = {}
    basket_sizes = Counter()
    item_counts = Counter()
    bands = Counter()
    for order in orders.values():
        if len(order["customers"]) == 1:
            customer = next(iter(order["customers"]))
            customer_orders[customer] += 1
            stats = customer_stats.setdefault(customer, {"last":order["date"], "value":Decimal(0)})
            stats["last"] = max(stats["last"],order["date"])
            stats["value"] += order["value"]
        size = len(order["items"])
        basket_sizes["1" if size == 1 else "2-5" if size <= 5 else "6-15" if size <= 15 else "16+"] += 1
        item_counts.update(order["items"])
        val = order["value"]
        bands["Under £25" if val < 25 else "£25–49" if val < 50 else "£50–99" if val < 100 else "£100–249" if val < 250 else "£250+"] += 1
    frequencies = Counter("1" if x == 1 else "2–4" if x <= 4 else "5–9" if x <= 9 else "10+" for x in customer_orders.values())

    def summarize(bucket, label, keys):
        return [{label: key, "sales_gbp": float(round(bucket[key]["sales_gbp"], 2)),
                 "units": bucket[key]["units"], "invoices": len(bucket[key]["orders"])} for key in keys]
    product_list = [{**p, "sales_gbp": float(round(p["sales_gbp"], 2))} for p in products.values()]
    product_list.sort(key=lambda p: (-p["units"], p["stock_code"]))
    # Bounded descriptive basket associations for own-shop uploads: top 100
    # SKUs by basket occurrence, all invoices as denominator, no ML prediction.
    candidate_items = dict(item_counts.most_common(100))
    pair_counts = Counter()
    for order in orders.values():
        pair_counts.update(combinations(sorted(order["items"].intersection(candidate_items)), 2))
    rules = []
    total_baskets = len(orders)
    for (a,b), count in pair_counts.items():
        if count < 2:
            continue
        for lhs,rhs in ((a,b),(b,a)):
            confidence = count / item_counts[lhs]
            rules.append({"lhs":lhs,"rhs":rhs,"lhs_description":products[lhs]["description"],
                          "rhs_description":products[rhs]["description"],"pair_count":count,
                          "test_support":count/total_baskets,"test_confidence":confidence,
                          "test_lift":confidence/(item_counts[rhs]/total_baskets),
                          "all_segments":1,"segment":None})
    rules.sort(key=lambda r:(-r["pair_count"],-r["test_confidence"],r["lhs"],r["rhs"]))
    # A transparent descriptive recency/frequency rubric, not fitted K-Means.
    reference = max(o["date"] for o in orders.values())
    segments = defaultdict(list)
    for customer, stats in customer_stats.items():
        recency = (reference-stats["last"]).days
        count = customer_orders[customer]
        name = "Lapsed (>90 days)" if recency > 90 else "Active repeat" if count >= 2 else "Recent one-time"
        segments[name].append((recency,count,stats["value"]))
    shop_segments=[{"segment":k,"customers":len(v),"avg_recency_days":sum(x[0] for x in v)/len(v),
                    "avg_invoices":sum(x[1] for x in v)/len(v),"avg_spend_gbp":float(sum(x[2] for x in v)/len(v))}
                   for k,v in sorted(segments.items())]
    return {
        "name": filename[:120], "benchmark": False,
        "monthly": summarize(months, "month", sorted(months)),
        "products": product_list, "countries": summarize(countries, "country", sorted(countries)),
        "weekdays": summarize(weekdays, "day", [d for d in ("Monday","Tuesday","Wednesday","Thursday","Friday","Saturday","Sunday") if d in weekdays]),
        "frequency": [{"invoice_band": b, "customers": frequencies[b]} for b in ("1", "2–4", "5–9", "10+")],
        "basket_bands": [{"band": b, "invoices": bands[b]} for b in ("Under £25","£25–49","£50–99","£100–249","£250+")],
        "segments": [], "metrics": {}, "rules": rules[:300], "shop_segments":shop_segments,
        "basket_sizes":[{"basket_size":k,"invoices":basket_sizes[k]} for k in ("1","2-5","6-15","16+")],
        "quality": {"raw_invoice_lines": quality["raw_invoice_lines"],
                    "exact_duplicate_lines_removed": quality["duplicates"],
                    "unique_rows_by_status": {"sale": quality["sale"], "cancellation": quality["cancellation"], "invalid_or_adjustment": quality["invalid_or_adjustment"]},
                    "eligible_invoices": len(orders), "eligible_sale_lines_without_customer_id": quality["missing_customer"]},
    }

def filtered_months(data, start="", end=""):
    return [x for x in data["monthly"] if (not start or x["month"] >= start) and (not end or x["month"] <= end)]
