"""Check the accounting and outputs of a completed full-data run."""

import json
import math
import sys
from pathlib import Path


root = Path(sys.argv[1])


def read(name):
    return json.loads((root / f"{name}.json").read_text(encoding="utf-8"))


manifest, quality = read("manifest"), read("quality")
assert manifest["raw_invoice_lines"] == quality["raw_invoice_lines"] == 1_067_371
assert manifest["sheets"] == quality["source_sheets"]
assert (sum(quality["unique_rows_by_status"].values()) + quality["exact_duplicate_lines_removed"]
        == quality["raw_invoice_lines"])
assert quality["eligible_invoices"] > 0
metrics, segments = read("model_metrics"), read("segments")
assert sum(row["customers"] for row in segments) == metrics["test_customers"]
assert sum(metrics["confusion"].values()) == metrics["test_customers"]
assert max(metrics["training_cutoffs"]) < metrics["test_cutoff"]
assert -1 <= metrics["held_out_silhouette"] <= 1
assert all(0 <= metrics[key] <= 1 for key in ("roc_auc", "pr_auc", "accuracy", "f1"))
rules = read("basket_rules")
assert 0 < rules["evaluation_baskets"] < rules["training_baskets"]
assert rules["candidate_rules"] > 0
rule_segments = {(row["lhs"], row["rhs"], row["segment"]) for row in rules["rules"]}
assert len(rule_segments) == len(rules["rules"])
assert sum(row["all_segments"] for row in rules["rules"]) == rules["candidate_rules"]
for row in rules["rules"]:
    lhs, rhs, pair, total = (row[key] for key in ("lhs_count", "rhs_count", "pair_count", "baskets"))
    assert 0 <= pair <= min(lhs, rhs) <= max(lhs, rhs) <= total
    assert math.isclose(row["test_support"], pair / total)
    if lhs and rhs:
        assert math.isclose(row["test_lift"], (pair / lhs) / (rhs / total))
    if row["all_segments"]:
        assert total == rules["evaluation_baskets"]
for name in ("01_best_sellers", "02_monthly_sales", "03_repeat_customer_frequency"):
    assert read(name)
hive = (root / "hive-results.tsv").read_text(encoding="utf-8")
assert all(header in hive for header in ("stock_code", "known_customers", "basket_size"))
mongo = read("mongo_queries")
assert len(read("mongo_catalog")) == 3
assert mongo["server_version"] and all(key in mongo for key in (
    "01_segments_by_repeat_rate", "02_bundles_for_one_product", "03_segment_bundles_above_baseline"
))
dashboard = Path(sys.argv[2]).read_text(encoding="utf-8")
assert dashboard.count("<figure>") == dashboard.count("<figcaption>") == 4
print("Validated the full dataset, model cohorts, basket-rule arithmetic, query outputs and four chart captions.")
