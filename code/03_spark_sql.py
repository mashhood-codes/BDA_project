"""Run numbered Spark SQL queries and export their bounded result sets."""

import json
import sys
from pathlib import Path

from pyspark.sql import SparkSession


root, out = sys.argv[1:]
spark = SparkSession.builder.appName("Retail II Spark SQL").getOrCreate()
for name in ("sales", "invoices"):
    spark.read.parquet(f"{root}/curated/{name}").createOrReplaceTempView(name)

queries = {
    "01_best_sellers": """
        SELECT stock_code, MAX(description) AS description,
               SUM(quantity) AS units, CAST(ROUND(SUM(line_sales), 2) AS DOUBLE) AS sales_gbp
        FROM sales GROUP BY stock_code ORDER BY units DESC, stock_code LIMIT 15
    """,
    "02_monthly_sales": """
        SELECT month, COUNT(DISTINCT invoice) AS invoices,
               CAST(ROUND(SUM(line_sales), 2) AS DOUBLE) AS sales_gbp
        FROM sales GROUP BY month ORDER BY month
    """,
    "03_repeat_customer_frequency": """
        WITH frequency AS (
            SELECT customer_id, COUNT(*) AS orders
            FROM invoices WHERE customer_id IS NOT NULL GROUP BY customer_id
        )
        SELECT CASE WHEN orders = 1 THEN '1' WHEN orders <= 4 THEN '2–4'
                    WHEN orders <= 9 THEN '5–9' ELSE '10+' END AS invoice_band,
               COUNT(*) AS customers
        FROM frequency GROUP BY 1 ORDER BY MIN(orders)
    """,
}
for name, query in queries.items():
    result = spark.sql(query)
    result.show(30, truncate=False)
    records = [row.asDict() for row in result.collect()]
    Path(out, f"{name}.json").write_text(
        json.dumps(records, indent=2, ensure_ascii=False) + "\n", encoding="utf-8"
    )
spark.stop()
