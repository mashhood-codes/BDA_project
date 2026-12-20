"""Fit temporally separated repeat-purchase and customer segmentation models."""

import json
import sys
from pathlib import Path

from pyspark.ml import Pipeline
from pyspark.ml.classification import LogisticRegression
from pyspark.ml.clustering import KMeans
from pyspark.ml.evaluation import BinaryClassificationEvaluator, ClusteringEvaluator
from pyspark.ml.feature import StandardScaler, VectorAssembler
from pyspark.sql import SparkSession, functions as F


root, out = sys.argv[1:]
spark = SparkSession.builder.appName("Retail II customer models").getOrCreate()
spark.conf.set("spark.sql.session.timeZone", "UTC")
invoices = (
    spark.read.parquet(f"{root}/curated/invoices")
    .where("customer_id IS NOT NULL")
    .withColumn("day", F.to_date("invoice_date"))
    .cache()
)
train_days = ["2010-06-01", "2010-09-01", "2010-12-01", "2011-03-01", "2011-06-01"]
test_day = "2011-09-01"
cutoffs = spark.createDataFrame([(day,) for day in [*train_days, test_day]], ["as_of"])
cutoffs = cutoffs.withColumn("as_of", F.to_date("as_of"))
dated = invoices.crossJoin(F.broadcast(cutoffs))
history = (
    dated.where("day >= date_sub(as_of, 180) AND day < as_of")
    .groupBy("as_of", "customer_id").agg(
        F.datediff(F.col("as_of"), F.max("day")).alias("recency"),
        F.count("*").alias("frequency"),
        F.sum("invoice_sales").cast("double").alias("monetary"),
    )
)
labels = (
    dated.where("day >= as_of AND day < date_add(as_of, 60)")
    .select("as_of", "customer_id").distinct().withColumn("label", F.lit(1.0))
)
features = (
    history.join(labels, ["as_of", "customer_id"], "left").fillna(0.0, ["label"])
    .withColumn("log_frequency", F.log1p("frequency"))
    .withColumn("log_monetary", F.log1p("monetary")).cache()
)
columns = ["recency", "log_frequency", "log_monetary"]
assembler = VectorAssembler(inputCols=columns, outputCol="assembled")
scaler = StandardScaler(inputCol="assembled", outputCol="features", withMean=True)
train = features.where(F.col("as_of") < F.lit(test_day))
test = features.where(F.col("as_of") == F.lit(test_day))
logistic = Pipeline(stages=[
    assembler, scaler, LogisticRegression(maxIter=35, regParam=0.05),
]).fit(train)
predicted = logistic.transform(test).cache()
counts = predicted.agg(
    F.count("*").alias("n"),
    F.sum((F.col("label") == 1).cast("int")).alias("positive"),
    *[
        F.sum(((F.col("label") == label) & (F.col("prediction") == prediction)).cast("int"))
        .alias(name)
        for name, label, prediction in [("tp",1,1), ("fp",0,1), ("tn",0,0), ("fn",1,0)]
    ],
).first().asDict()
def ratio(numerator, denominator):
    return numerator / denominator if denominator else 0.0


tp, fp, tn, fn = (counts[key] for key in ("tp", "fp", "tn", "fn"))
training_rate = train.agg(F.avg("label")).first()[0]
baseline_positive = training_rate >= 0.5
metrics = {
    "training_cutoffs": train_days, "test_cutoff": test_day,
    "lookback_days": 180, "prediction_days": 60,
    "training_snapshots": train.count(), "test_customers": counts["n"],
    "test_repeat_rate": ratio(counts["positive"], counts["n"]),
    "accuracy": ratio(tp + tn, counts["n"]),
    "precision": ratio(tp, tp + fp), "recall": ratio(tp, tp + fn),
    "f1": ratio(2 * tp, 2 * tp + fp + fn),
    "roc_auc": BinaryClassificationEvaluator(metricName="areaUnderROC").evaluate(predicted),
    "pr_auc": BinaryClassificationEvaluator(metricName="areaUnderPR").evaluate(predicted),
    "majority_baseline_accuracy": ratio(counts["positive"] if baseline_positive
                                        else counts["n"] - counts["positive"], counts["n"]),
    "confusion": {key: counts[key] for key in ("tp", "fp", "tn", "fn")},
}
cluster = Pipeline(stages=[
    assembler, scaler, KMeans(k=3, seed=323, predictionCol="segment"),
]).fit(train.where(F.col("as_of") == F.lit(train_days[-1])))
segments = cluster.transform(test).select(
    "customer_id", "segment", "recency", "frequency", "monetary", "label", "features"
).cache()
metrics["kmeans_k"] = 3
metrics["held_out_silhouette"] = ClusteringEvaluator(predictionCol="segment").evaluate(segments)
profiles = segments.groupBy("segment").agg(
    F.count("*").alias("customers"), F.avg("recency").alias("avg_recency_days"),
    F.avg("frequency").alias("avg_invoices"), F.avg("monetary").alias("avg_spend_gbp"),
    F.avg("label").alias("observed_repeat_rate"),
).orderBy("segment").collect()
segments.select("customer_id", "segment").write.mode("overwrite").parquet(f"{root}/results/segments")
logistic.write().overwrite().save(f"{root}/models/retention")
cluster.write().overwrite().save(f"{root}/models/kmeans")
for filename, record in [("model_metrics", metrics), ("segments", [row.asDict() for row in profiles])]:
    Path(out, f"{filename}.json").write_text(json.dumps(record, indent=2) + "\n", encoding="utf-8")
print(json.dumps(metrics, indent=2))
spark.stop()
