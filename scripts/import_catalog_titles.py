"""Apply manually verified catalog titles to products in one dataset."""

import argparse
import csv
from contextlib import closing
from pathlib import Path
from urllib.parse import urlsplit

from backend.library.scoped_store import ScopedProductLibrary, identifier


def import_titles(library, dataset_id, filename):
    with Path(filename).open(encoding="utf-8-sig", newline="") as stream:
        reader = csv.DictReader(stream, strict=True)
        if reader.fieldnames != ["parent_asin", "product_title", "source_url"]:
            raise ValueError("Expected parent_asin,product_title,source_url headers.")
        entries = {}
        for row in reader:
            if None in row or any(value is None for value in row.values()):
                raise ValueError(f"Incorrect column count near line {reader.line_num}.")
            parent = identifier(row["parent_asin"].strip(), "parent_asin")
            title = identifier(row["product_title"].strip(), "product_title")
            url = row["source_url"].strip()
            parsed = urlsplit(url)
            if parsed.scheme != "https" or not parsed.hostname or parsed.username is not None:
                raise ValueError(f"{parent}: source_url must be an HTTPS catalog link.")
            if parent in entries:
                raise ValueError(f"{parent}: duplicate ASIN.")
            entries[parent] = (title, url)
    if not entries:
        raise ValueError("Supply at least one verified catalog title.")
    library.initialize()
    with closing(library.connect()) as connection, connection:
        connection.execute("BEGIN IMMEDIATE")
        for parent, (title, url) in entries.items():
            product = connection.execute(
                "SELECT product_pk FROM rw_products WHERE dataset_id=? AND parent_asin=?",
                (dataset_id, parent),
            ).fetchone()
            if product is None:
                raise ValueError(f"{parent}: product not found in dataset {dataset_id}.")
            connection.execute(
                """INSERT INTO rw_catalog_titles(product_pk, product_title, source_url)
                   VALUES (?, ?, ?) ON CONFLICT(product_pk) DO UPDATE SET
                   product_title=excluded.product_title, source_url=excluded.source_url""",
                (product[0], title, url),
            )
    return len(entries)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--dataset-id", required=True)
    parser.add_argument("--source", type=Path, required=True)
    parser.add_argument("--db", type=Path)
    args = parser.parse_args()
    try:
        count = import_titles(ScopedProductLibrary(args.db), args.dataset_id, args.source)
    except (ValueError, OSError, csv.Error) as error:
        parser.error(str(error))
    print(f"Updated {count} product titles in {args.dataset_id}.")


if __name__ == "__main__":
    main()
