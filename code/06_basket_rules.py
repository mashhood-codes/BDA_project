"""Mine FP-Growth rules, then evaluate their counts in later baskets."""

import json
import sys
from pathlib import Path

from pyspark.ml.fpm import FPGrowth
from pyspark.sql import SparkSession, functions as F


root, out = sys.argv[1:]
spark = SparkSession.builder.appName("Retail II cross-selling").getOrCreate()
spark.conf.set("spark.sql.session.timeZone", "UTC")
cutoff = "2011-09-01"
invoices = spark.read.parquet(f"{root}/curated/invoices")
earlier = invoices.where(F.to_date("invoice_date") < F.lit(cutoff)).select("items").cache()
model = FPGrowth(
    itemsCol="items", minSupport=0.015, minConfidence=0.35, numPartitions=8
).fit(earlier)
rules = (
    model.associationRules.where(
        (F.size("antecedent") == 1) & (F.size("consequent") == 1) & (F.col("lift") > 1)
    ).select(
        F.col("antecedent")[0].alias("lhs"), F.col("consequent")[0].alias("rhs"),
        F.col("support").alias("train_support"),
        F.col("confidence").alias("train_confidence"), F.col("lift").alias("train_lift"),
    ).orderBy(F.desc("train_lift"), F.desc("train_support"), "lhs", "rhs").limit(40).cache()
)
segments = spark.read.parquet(f"{root}/results/segments")
later = (
    invoices.where((F.to_date("invoice_date") >= F.lit(cutoff))
                   & (F.to_date("invoice_date") < F.date_add(F.lit(cutoff), 60)))
    .join(segments, "customer_id", "left").select("items", "segment").cache()
)
rule_keys = ["lhs", "rhs", "train_support", "train_confidence", "train_lift"]
evaluated = later.crossJoin(F.broadcast(rules)).select(
    *rule_keys, "segment",
    F.array_contains("items", F.col("lhs")).alias("has_lhs"),
    F.array_contains("items", F.col("rhs")).alias("has_rhs"),
)
# Group by the rule first so the rollup can produce both per-segment and overall counts.
summary = evaluated.rollup(*rule_keys, "segment").agg(
    F.grouping("segment").alias("all_segments"),
    F.count("*").alias("baskets"),
    F.sum(F.col("has_lhs").cast("int")).alias("lhs_count"),
    F.sum(F.col("has_rhs").cast("int")).alias("rhs_count"),
    F.sum((F.col("has_lhs") & F.col("has_rhs")).cast("int")).alias("pair_count"),
).where("train_lift IS NOT NULL AND (all_segments = 1 OR segment IS NOT NULL)")
summary = (
    summary.withColumn("test_support", F.col("pair_count") / F.col("baskets"))
    .withColumn("test_confidence", F.expr("try_divide(pair_count, lhs_count)"))
    .withColumn("test_lift", F.expr("try_divide(test_confidence * baskets, rhs_count)"))
    .withColumn("enough_pairs", F.col("pair_count") >= 20)
    .orderBy(F.desc("all_segments"), F.desc("pair_count"), "lhs", "rhs", "segment")
)
labels = (
    spark.read.parquet(f"{root}/curated/sales").where("description IS NOT NULL")
    .groupBy("stock_code").agg(F.max("description").alias("description"))
)
summary = (
    summary.join(labels.select(F.col("stock_code").alias("lhs"),
                               F.col("description").alias("lhs_description")), "lhs", "left")
    .join(labels.select(F.col("stock_code").alias("rhs"),
                        F.col("description").alias("rhs_description")), "rhs", "left")
    .orderBy(F.desc("all_segments"), F.desc("pair_count"), "lhs", "rhs", "segment")
)
results = [row.asDict() for row in summary.collect()]
payload = {
    "training_baskets": earlier.count(),
    "evaluation_baskets": later.count(),
    "candidate_rules": rules.count(),
    "cutoff": cutoff,
    "evaluation_days": 60,
    "min_support": 0.015,
    "min_confidence": 0.35,
    "minimum_pair_count_for_interpretation": 20,
    "rules": results,
}
Path(out, "basket_rules.json").write_text(json.dumps(payload, indent=2) + "\n", encoding="utf-8")
print(json.dumps({key: val for key, val in payload.items() if key != "rules"}, indent=2))
spark.stop()
