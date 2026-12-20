CREATE DATABASE IF NOT EXISTS retail_retention;
USE retail_retention;

CREATE EXTERNAL TABLE IF NOT EXISTS sales (
    invoice STRING, stock_code STRING, description STRING, quantity INT,
    invoice_date TIMESTAMP, unit_price DECIMAL(14,4), customer_id STRING,
    country STRING, line_sales DECIMAL(24,4), month STRING
) STORED AS PARQUET LOCATION '${hivevar:root}/curated/sales';

CREATE EXTERNAL TABLE IF NOT EXISTS invoices (
    invoice STRING, invoice_date TIMESTAMP, customer_id STRING,
    items ARRAY<STRING>, invoice_sales DECIMAL(34,4), units BIGINT
) STORED AS PARQUET LOCATION '${hivevar:root}/curated/invoices';

ALTER TABLE sales SET LOCATION '${hivevar:root}/curated/sales';
ALTER TABLE invoices SET LOCATION '${hivevar:root}/curated/invoices';

-- Hive Q4. Which products earn the most merchandise sales?
SELECT stock_code, MAX(description) AS description, ROUND(SUM(line_sales), 2) AS sales_gbp
FROM sales GROUP BY stock_code ORDER BY sales_gbp DESC, stock_code LIMIT 10;

-- Hive Q5. Where are customers and merchandise sales concentrated?
SELECT country, COUNT(DISTINCT customer_id) AS known_customers,
       COUNT(DISTINCT invoice) AS invoices, ROUND(SUM(line_sales), 2) AS sales_gbp
FROM sales GROUP BY country ORDER BY sales_gbp DESC, country LIMIT 10;

-- Hive Q6. How many invoices contain one or several distinct SKUs?
SELECT CASE WHEN SIZE(items) = 1 THEN '1' WHEN SIZE(items) <= 5 THEN '2-5'
            WHEN SIZE(items) <= 15 THEN '6-15' ELSE '16+' END AS basket_size,
       COUNT(*) AS invoices
FROM invoices
GROUP BY CASE WHEN SIZE(items) = 1 THEN '1' WHEN SIZE(items) <= 5 THEN '2-5'
              WHEN SIZE(items) <= 15 THEN '6-15' ELSE '16+' END
ORDER BY MIN(SIZE(items));
