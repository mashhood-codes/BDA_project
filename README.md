# Customer Retention and Cross-Selling

A reproducible retail analytics pipeline for CS323L Big Data Analytics, Track B, E-Commerce and Retail. It identifies best-selling merchandise, measures repeat purchasing across customer segments, and checks whether product associations discovered in earlier invoices recur in later baskets.

## RetailLens web application

RetailLens is a separate, authenticated end-user application backed by the existing measured analytical exports. Shop owners can register, explore sales, products, retention, FP-Growth associations and EDA, import a bounded sales CSV, maintain their actual inventory and export results. The original distributed analysis and dashboard remain available. [Hosted RetailLens](https://bda-aumc-project.vercel.app/) presents a public product entry page and optional published historical analysis. Persistent accounts and private shop data on Vercel require PostgreSQL.

### Run the full web application locally

```bash
docker compose up --build
```

Open **http://localhost:8000** and create an account. A Docker volume persists accounts, inventory and private uploaded aggregates. No external database or downloaded UCI dataset is required for the benchmark mode. See [web application guide](web/README.md) for development, hosting, limitations and refreshing the Spark/Hive exports.

## Project files

The numbered pipeline lives in [`code/`](code/), the local service setup in [`infra/`](infra/), and the entry point in [`run.sh`](run.sh).

[Project report (PDF)](docs/CS323L_Project_Group_233807.pdf) · [Editable report (Word)](docs/CS323L_Project_Group_233807.docx)

## What the pipeline answers

1. Which products lead by units sold and by merchandise sales value?
2. Which customer segments buy again within 60 days, and how well can past invoice history identify repeat purchases?
3. Which products are bought together more often than expected, and which associations recur in later invoices and identifiable customer segments?

## Full-data results

The measured Docker run ingested **1,067,371** raw lines and retained **1,003,214** merchandise lines across **39,516** eligible invoices. SKU **84077**, World War 2 Gliders, led by volume with **106,139 units**. SKU **22423**, Regency Cakestand 3 Tier, led by sales value at **£330,590.32**.

On the September 2011 cohort, **49.0% of 2,768 customers** bought again within 60 days. Logistic regression reached **0.729 ROC AUC** and **66.2% accuracy**, compared with **51.0%** for the training-majority baseline. At the default classification threshold, precision was **79.7%** and recall was **41.5%**. The three K-Means segments had held-out silhouette **0.516**. The most frequent-buying segment had a **79.6%** observed repeat rate.

FP-Growth generated 40 candidate product rules for later evaluation. Red spotty paper plates → red spotty paper cups had **43 joint purchases in 3,754 later invoices**. This gave **1.15% support**, **55.1% confidence**, and **37.63 lift**. Cups were rare overall, so the high relative lift represents a small share of all invoices.

![Dashboard from the full Online Retail II run showing unit sales, monthly sales, repeat purchasing, and later basket rules](docs/dashboard.png)

[Open the dashboard HTML](dashboard/retail-retention.html) · [Measured output files](docs/results/) · [Demo runbook](docs/demo.md)

## Data and architecture

Use both worksheets of the [UCI Online Retail II release](https://archive.ics.uci.edu/dataset/502/online+retail+ii) or its [full CSV mirror](https://www.kaggle.com/datasets/mashlyn/online-retail-ii-uci). The source has 1,067,371 invoice lines from a UK online retailer. The ingestion stage checks the full row count and writes an input hash, file size, and per-source counts. UCI releases the data under CC BY 4.0.

```mermaid
flowchart LR
    A[UCI Online Retail II] --> B[HDFS raw snapshot]
    B --> C[PySpark RDD audit and DataFrame cleaning]
    C --> D[Curated Parquet in HDFS]
    D --> E[Spark SQL and HiveQL]
    E --> F[MongoDB reporting collections]
    D --> G[MLlib retention and segmentation]
    D --> H[FP-Growth]
    G --> H
    F --> I[Plotly dashboard and query evidence]
    G --> I
    H --> I
```

The raw layer retains the source. The curated layer counts cancellations, invalid rows, non-merchandise codes and exact duplicates separately. Product and basket analysis includes eligible sales without customer IDs. Segmentation and retention use buyers with identified customer IDs. Merchandise sales measure positive eligible lines in GBP, before refund reconciliation. The product filter accepts a five-digit code followed by optional letters.

The five Vs here are the million-row volume, two years of timestamped transactions as a historical batch, the variety of invoice, product, customer and country attributes, veracity issues such as missing IDs and cancellations, and the value of targeting customer groups and choosing bundles using purchase evidence.

## Run the pipeline

Run on Linux with Java, Hadoop/HDFS, Spark with PySpark, HiveServer2/Beeline, Python 3.9 or later, and a reachable MongoDB service. Use the lab installation where available. The scripts run Spark in local worker mode by default, while input and analytical tables use HDFS.

The measured run used Hadoop **3.4.1**, Spark **4.0.1**, Hive **4.2.1**, MongoDB **7.0.50**, Python **3.9.25**, and Plotly **6.3.1**. HDFS reported one live DataNode and replication factor one.

Download the official workbook or full CSV ZIP using the links above. Keep the download outside version control. With the lab services running and their Hadoop client configuration active, install the Python dependencies and run:

```bash
python3 -m pip install -r requirements.txt
export BDA_MONGO_URI='mongodb://bda-retail-mongo:27017'
bash run.sh /projects/retail-bda/online_retail_II.xlsx
```

For the mirror, pass the downloaded ZIP path directly. The runner records HDFS storage evidence, runs three Spark SQL queries and three HiveQL queries against the same curated data, publishes and queries MongoDB, evaluates the models and rules, and validates the outputs. Open `dashboard/retail-retention.html` in a browser after it finishes. Detailed evidence and model metrics are saved to `artifacts/`.

### Existing Docker lab

The project uses the lab image `mashhood-hive-lab:4.2.1` and the Spark installation in the existing lab volume. The project container has its own NameNode and Hive metastore.

```powershell
docker network create bda-retail
docker run -d --name bda-retail-mongo --network bda-retail -v bda-retail-mongo-data:/data/db mongo:7
docker run -d --name bda-retail-lab --network bda-retail --memory 4g --mount type=volume,src=completed_hive_lab_hive_state,dst=/state,readonly --entrypoint sleep mashhood-hive-lab:4.2.1 infinity
docker exec bda-retail-lab mkdir -p /projects/retail-bda
docker cp code bda-retail-lab:/projects/retail-bda/
docker cp infra bda-retail-lab:/projects/retail-bda/
docker cp run.sh bda-retail-lab:/projects/retail-bda/
docker cp requirements.txt bda-retail-lab:/projects/retail-bda/
$hadoopWeb = Join-Path $env:USERPROFILE 'Desktop/assignment/Big Data analysis/Completed_Hive_Lab/hadoop-web'
docker cp $hadoopWeb bda-retail-lab:/projects/retail-bda/
$wheelDir = Join-Path $env:TEMP 'retail-bda-linux-wheels'
python -m pip download --only-binary=:all: --platform manylinux2014_x86_64 --python-version 39 --dest $wheelDir -r requirements.txt
docker cp $wheelDir bda-retail-lab:/projects/retail-bda/wheels
docker exec -it bda-retail-lab bash
```

Reuse the network and project containers when they already exist. Copy the downloaded dataset into `/projects/retail-bda/` with `docker cp`. The lab Spark executable is under `/state/kafka-python/pyspark/bin`. The lab's `hadoop-web` directory supplies the HDFS web assets required by this image.

```bash
cd /projects/retail-bda
export PATH="/state/kafka-python/pyspark/bin:$PATH"
export HADOOP_CLASSPATH="$PWD/hadoop-web"
mkdir -p "$PWD/python"
for wheel in wheels/*.whl; do python3 -m zipfile -e "$wheel" "$PWD/python"; done
export PYTHONPATH="$PWD/python:/state/kafka-python"
bash infra/start-lab-services.sh "$PWD/runtime"
export HADOOP_CONF_DIR="$PWD/runtime/conf" HIVE_CONF_DIR="$PWD/runtime/conf"
export BDA_HIVE_JDBC='jdbc:hive2://127.0.0.1:11000/default'
export BDA_MONGO_URI='mongodb://bda-retail-mongo:27017'
bash run.sh "$PWD/online_retail_II.xlsx"
```

From the host, copy the dashboard with `docker cp bda-retail-lab:/projects/retail-bda/dashboard ./dashboard`. The MongoDB collections contain aggregate results. The HDFS model paths hold the fitted pipelines.

## Evaluation design

| Analysis | Method | Evaluation |
| --- | --- | --- |
| Repeat purchase | MLlib logistic regression on 180 days of recency, invoice frequency and spend | Train on five earlier cohort dates. Hold out the September 2011 cohort. A positive label is an eligible purchase within 60 days. Report ROC AUC, PR AUC, precision, recall, F1 and majority accuracy. |
| Customer segments | MLlib K-Means on standardized recency and log-transformed frequency and spend | Fit three clusters on the June 2011 cohort. Score the September cohort and report silhouette, profile averages and observed repeat rates. |
| Cross-selling | Spark FP-Growth on one distinct SKU array per invoice | Mine the earlier invoices using 1.5% support and 35% confidence. Check selected one-to-one rules in the September cohort's 60-day period, both overall and by customer segment. Use a minimum of 20 later matching baskets when highlighting a result. |

The same customer can appear at successive dates. Customer ID is excluded from model features. Customer segments assigned at the cutoff are only used for identified customers with enough history to appear in the cohort. Lift describes co-purchase association, and the model evaluates a historical period for one retailer.

## Query map and repository

| Question | Spark SQL | HiveQL |
| --- | --- | --- |
| Best sellers | 01 units by product, 02 monthly merchandise sales | 04 products ranked by sales value |
| Customers and retention | 03 customer invoice-frequency distribution | 05 known customers and sales by country |
| Product associations | FP-Growth and later-invoice rule validation | 06 basket-size distribution |

MongoDB stores product, month, customer-frequency, segment and rule aggregates in naturally grouped documents. The run performs three reporting queries after the SQL stages and three additional queries for segment and basket results.

- `code/` holds the numbered pipeline stages and output checks.
- `code/10_review_results.ipynb` opens the recorded outputs in Jupyter for the live demonstration.
- `infra/` holds the isolated Hadoop and Hive setup for the existing lab container.
- `run.sh` runs the stages in order and stops when a command fails.

The [UCI dataset](https://archive.ics.uci.edu/dataset/502/online+retail+ii) is credited to Daqing Chen. ML and mining use the [Spark MLlib APIs](https://spark.apache.org/docs/latest/ml-guide.html) and [Spark FP-Growth](https://spark.apache.org/docs/latest/ml-frequent-pattern-mining.html).
