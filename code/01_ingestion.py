"""Normalize the full UCI workbook or the documented full CSV mirror."""

import argparse
import csv
import hashlib
import io
import json
from pathlib import Path
from zipfile import ZipFile


SOURCE_URL = "https://archive.ics.uci.edu/dataset/502/online+retail+ii"
MIRROR_URL = "https://www.kaggle.com/datasets/mashlyn/online-retail-ii-uci"
HEADER = ("invoice", "stockcode", "description", "quantity",
          "invoicedate", "price", "customerid", "country")


def write_records(writer, rows, source):
    header = tuple(str(value).lower().replace(" ", "") for value in next(rows))
    if header != HEADER:
        raise ValueError(f"Unexpected columns in {source}: {header}")
    count = 0
    for row_number, row in enumerate(rows, 2):
        if any(value is not None and value != "" for value in row):
            writer.writerow([source, row_number, *row])
            count += 1
    return count


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("dataset", type=Path)
    parser.add_argument("output_dir", type=Path)
    args = parser.parse_args()
    args.output_dir.mkdir(parents=True, exist_ok=True)

    sheets = {}
    fields = [
        "invoice", "stock_code", "description", "quantity",
        "invoice_date", "unit_price", "customer_id", "country",
    ]
    with (args.output_dir / "transactions.csv").open("w", encoding="utf-8", newline="") as handle:
        writer = csv.writer(handle, doublequote=False, escapechar="\\")
        writer.writerow(["sheet", "source_row", *fields])
        if args.dataset.suffix.lower() == ".xlsx":
            from openpyxl import load_workbook

            workbook = load_workbook(args.dataset, read_only=True, data_only=True)
            try:
                if len(workbook.worksheets) != 2:
                    raise ValueError("Online Retail II should have two worksheets")
                for sheet in workbook.worksheets:
                    sheets[sheet.title] = write_records(writer, sheet.values, sheet.title)
            finally:
                workbook.close()
        elif args.dataset.suffix.lower() == ".zip":
            with ZipFile(args.dataset) as archive:
                name = "online_retail_II.csv"
                with archive.open(name) as raw, io.TextIOWrapper(raw, encoding="utf-8-sig", newline="") as csv_file:
                    sheets[name] = write_records(writer, csv.reader(csv_file), name)
        else:
            raise ValueError("Pass the official .xlsx workbook or the documented .zip CSV mirror")

    total = sum(sheets.values())
    if total != 1_067_371:
        raise ValueError(f"Expected the complete UCI release, got {total:,} rows")
    digest = hashlib.sha256()
    with args.dataset.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    manifest = {
        "source": SOURCE_URL,
        "download_source": SOURCE_URL if args.dataset.suffix.lower() == ".xlsx" else MIRROR_URL,
        "raw_filename": args.dataset.name,
        "raw_bytes": args.dataset.stat().st_size,
        "raw_sha256": digest.hexdigest(),
        "csv_bytes": (args.output_dir / "transactions.csv").stat().st_size,
        "raw_invoice_lines": total,
        "sheets": sheets,
    }
    (args.output_dir / "manifest.json").write_text(
        json.dumps(manifest, indent=2) + "\n", encoding="utf-8"
    )
    print(json.dumps(manifest, indent=2))


if __name__ == "__main__":
    main()
