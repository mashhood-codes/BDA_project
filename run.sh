#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")"

if [[ $# -ne 1 ]]; then
  printf 'Usage: bash run.sh /path/to/online_retail_II.xlsx (or CSV mirror ZIP)\n' >&2
  exit 2
fi

dataset="$(realpath "$1")"
case "$dataset" in
  *.xlsx) raw_name=online_retail_II.xlsx ;;
  *.zip) raw_name=online_retail_II.csv.zip ;;
  *) printf 'Expected an .xlsx or .zip dataset file.\n' >&2; exit 2 ;;
esac
python_bin="${BDA_PYTHON:-python3}"
export PYSPARK_PYTHON="$python_bin"
: "${BDA_MONGO_URI:?Set BDA_MONGO_URI to the running project MongoDB server}"
root="${BDA_HDFS_ROOT:-/projects/bda-retail-retention}"
jdbc="${BDA_HIVE_JDBC:-jdbc:hive2://localhost:10000/default}"
hive_user="${BDA_HIVE_USER:-$(id -un)}"

if ! [[ "$root" =~ ^(/[[:alnum:]_-]+){2,}$ ]]; then
  printf 'BDA_HDFS_ROOT must be a dedicated absolute HDFS path with at least two components.\n' >&2
  exit 2
fi

mkdir -p data artifacts dashboard
artifact_dir="$PWD/artifacts"
spark_job() {
  spark-submit --master "${BDA_SPARK_MASTER:-local[4]}" \
    --driver-memory "${BDA_SPARK_DRIVER_MEMORY:-2g}" \
    --conf "spark.sql.shuffle.partitions=${BDA_SPARK_PARTITIONS:-16}" \
    --conf spark.ui.showConsoleProgress=false \
    "$1" "$root" "$artifact_dir"
}

"$python_bin" code/01_ingestion.py "$dataset" "$PWD/data"
cp data/manifest.json artifacts/manifest.json
hdfs dfs -mkdir -p "$root/raw"
hdfs dfs -put -f "$dataset" "$root/raw/$raw_name"
hdfs dfs -put -f data/transactions.csv "$root/raw/transactions.csv"
hdfs dfs -put -f data/manifest.json "$root/raw/manifest.json"
{
  hdfs version
  hdfs dfs -ls -h "$root/raw"
  hdfs dfs -stat '%n %b bytes replication=%r block_size=%o' "$root/raw/$raw_name" "$root/raw/transactions.csv"
  hdfs fsck "$root/raw" -files -blocks -locations
} | tee artifacts/hdfs-evidence.txt

spark_job code/02_prepare.py
spark_job code/03_spark_sql.py
beeline -u "$jdbc" -n "$hive_user" --force=false --hivevar "root=$root" \
  --outputformat=tsv2 -f code/04_hive.hql | tee artifacts/hive-results.tsv
"$python_bin" code/07_mongodb.py "$artifact_dir" catalog
spark_job code/05_customer_models.py
spark_job code/06_basket_rules.py
"$python_bin" code/07_mongodb.py "$artifact_dir" analytics
"$python_bin" code/08_dashboard.py "$artifact_dir" dashboard/retail-retention.html
"$python_bin" code/09_validate.py "$artifact_dir" dashboard/retail-retention.html
