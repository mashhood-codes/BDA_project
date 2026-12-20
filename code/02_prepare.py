"""Audit the full HDFS snapshot and write retail tables as Parquet."""

import json
import sys
from pathlib import Path

from pyspark.sql import SparkSession, functions as F


ROOT, OUT = sys.argv[1:]
spark = SparkSession.builder.appName("Retail II preparation").getOrCreate()
spark.conf.set("spark.sql.session.timeZone", "UTC")
source = spark.read.option("header", True).option("multiLine", True).csv(
    f"{ROOT}/raw/transactions.csv"
)
source = source.cache()
quality_by_sheet = dict(
    source.select("sheet").rdd.map(lambda row: (row.sheet, 1))
    .reduceByKey(lambda left, right: left + right).collect()
)
columns = [
    "invoice", "stock_code", "description", "quantity", "invoice_date",
    "unit_price", "customer_id", "country",
]
clean = source.select(*[F.trim(F.col(name)).alias(name) for name in columns])
clean = (
    clean.withColumn("invoice", F.upper("invoice"))
    .withColumn("stock_code", F.upper("stock_code"))
    .withColumn("quantity", F.expr("try_cast(quantity as int)"))
    .withColumn("unit_price", F.expr("try_cast(unit_price as decimal(14,4))"))
    .withColumn("invoice_date", F.expr("try_cast(invoice_date as timestamp)"))
    .withColumn("customer_id", F.regexp_replace("customer_id", r"\.0$", ""))
    .withColumn("customer_id", F.when(F.col("customer_id").rlike(r"^\d+$"), F.col("customer_id")))
)
clean = clean.withColumn(
    "row_status",
    F.when(F.col("invoice").startswith("C"), "cancellation")
    .when(
        F.col("invoice").isNull()
        | F.col("stock_code").isNull()
        | F.col("invoice_date").isNull()
        | F.col("quantity").isNull()
        | F.col("unit_price").isNull()
        | (F.col("quantity") <= 0)
        | (F.col("unit_price") <= 0),
        "invalid_or_adjustment",
    )
    .when(~F.col("stock_code").rlike(r"^\d{5}[A-Z]*$"), "non_merchandise")
    .otherwise("sale"),
)
unique = clean.dropDuplicates().cache()
statuses = {row.row_status: row["count"] for row in unique.groupBy("row_status").count().collect()}
sales = (
    unique.filter(F.col("row_status") == "sale").drop("row_status")
    .withColumn("line_sales", (F.col("quantity") * F.col("unit_price")).cast("decimal(24,4)"))
    .withColumn("month", F.date_format("invoice_date", "yyyy-MM"))
    .cache()
)
invoices = sales.groupBy("invoice").agg(
    F.min("invoice_date").alias("invoice_date"),
    F.when(F.countDistinct("customer_id") == 1, F.max("customer_id")).alias("customer_id"),
    F.sort_array(F.collect_set("stock_code")).alias("items"),
    F.sum("line_sales").alias("invoice_sales"),
    F.sum("quantity").alias("units"),
)
sales.write.mode("overwrite").parquet(f"{ROOT}/curated/sales")
invoices.write.mode("overwrite").parquet(f"{ROOT}/curated/invoices")
raw_count = sum(quality_by_sheet.values())
status = {
    "spark_version": spark.version,
    "raw_invoice_lines": raw_count,
    "source_sheets": quality_by_sheet,
    "exact_duplicate_lines_removed": raw_count - sum(statuses.values()),
    "unique_rows_by_status": statuses,
    "eligible_sale_lines_without_customer_id": sales.filter("customer_id IS NULL").count(),
    "eligible_invoices": invoices.count(),
}
Path(OUT, "quality.json").write_text(json.dumps(status, indent=2) + "\n", encoding="utf-8")
print(json.dumps(status, indent=2))
spark.stop()
