"""Publish aggregate results and run three decision-oriented MongoDB queries."""

import json
import os
import sys
from pathlib import Path
from uuid import uuid4

from pymongo import ASCENDING, DESCENDING, MongoClient
from pymongo.operations import ReplaceOne


out = Path(sys.argv[1])
stage = sys.argv[2]
def read(name):
    return json.loads((out / f"{name}.json").read_text(encoding="utf-8"))


def publish(collection, records, generation):
    requests = [ReplaceOne({"_id": row["_id"]}, {**row, "generation": generation}, upsert=True)
                for row in records]
    if requests:
        collection.bulk_write(requests, ordered=False)
    collection.delete_many({"generation": {"$ne": generation}})


with MongoClient(os.environ["BDA_MONGO_URI"], serverSelectionTimeoutMS=10000) as client:
    client.admin.command("ping")
    database = client[os.environ.get("BDA_MONGO_DB", "bda_retail_retention")]
    if not database.name.startswith("bda_"):
        raise ValueError("Use a dedicated project database with a bda_ prefix")
    generation = str(uuid4())
    fields = {"generation": 0}
    if stage == "catalog":
        for collection, source, key in (
            (database.products, "01_best_sellers", "stock_code"),
            (database.monthly_sales, "02_monthly_sales", "month"),
            (database.customer_frequency, "03_repeat_customer_frequency", "invoice_band"),
        ):
            publish(collection, [{"_id": row[key], **row} for row in read(source)], generation)
        output = {
            "01_highest_grossing_products_in_best_sellers": list(
                database.products.find({}, fields).sort("sales_gbp", -1).limit(5)
            ),
            "02_complete_months_by_sales": list(
                database.monthly_sales.find({"month": {"$ne": "2011-12"}}, fields)
                .sort("sales_gbp", -1).limit(5)
            ),
            "03_customers_by_order_frequency": list(
                database.customer_frequency.find({}, fields).sort("customers", -1)
            ),
        }
        (out / "mongo_catalog.json").write_text(json.dumps(output, indent=2) + "\n", encoding="utf-8")
        print({key: len(rows) for key, rows in output.items()})
        sys.exit(0)
    if stage != "analytics":
        raise ValueError("Choose catalog or analytics")
    rules = read("basket_rules")["rules"]
    publish(database.segments, [{"_id": row["segment"], **row} for row in read("segments")], generation)
    publish(database.rules, [
        {"_id": f'{row["lhs"]}:{row["rhs"]}:{row["segment"]}', **row} for row in rules
    ], generation)
    database.rules.create_index([("lhs", ASCENDING), ("pair_count", DESCENDING)])
    database.rules.create_index([("segment", ASCENDING), ("test_lift", DESCENDING)])
    first_lhs = next(row["lhs"] for row in rules if row["all_segments"] == 1)
    results = {
        "01_segments_by_repeat_rate": list(database.segments.find({}, fields).sort("observed_repeat_rate", -1)),
        "02_bundles_for_one_product": list(database.rules.find(
            {"lhs": first_lhs, "all_segments": 1, "enough_pairs": True}, fields
        ).sort("pair_count", -1).limit(10)),
        "03_segment_bundles_above_baseline": list(database.rules.find(
            {"segment": {"$ne": None}, "enough_pairs": True, "test_lift": {"$gt": 1}}, fields
        ).sort([("test_lift", -1), ("pair_count", -1)]).limit(10)),
    }
    results["server_version"] = client.server_info()["version"]
    (out / "mongo_queries.json").write_text(
        json.dumps(results, indent=2) + "\n", encoding="utf-8"
    )
    print({key: len(rows) for key, rows in results.items() if isinstance(rows, list)})
