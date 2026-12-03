"""Idempotently preload genuine sampled Amazon Beauty reviews into SQLite.

Usage (run from project root):
    python -m scripts.seed_product_library
    python -m scripts.seed_product_library --max-products 20 --min-reviews 10

This script does not download data, train models, or invent product metadata.
"""
from __future__ import annotations

import argparse
from collections import Counter
from contextlib import closing
import csv
import hashlib
import json
from pathlib import Path

from backend.library.store import DEFAULT_DATABASE_PATH, ProductLibrary, PROJECT_ROOT
from scripts.model_artifacts import sha256_file

DEFAULT_SOURCE = PROJECT_ROOT / "data" / "raw" / "all_beauty_raw_sample_10000.jsonl"
SOURCE_ID = "Amazon-Reviews-2023/All_Beauty/reservoir_sample_10000"


def usable_review(record: dict) -> bool:
    """Preserve emoji-only reviews for browsing, but not blank text."""
    try:
        rating = float(record.get("rating"))
    except (TypeError, ValueError):
        return False
    return (bool(str(record.get("parent_asin") or "").strip())
            and isinstance(record.get("text"), str)
            and bool(record["text"].strip())
            and rating in (1., 2., 3., 4., 5.))


def read_verified_product_titles(file_path: Path | None) -> dict[str, str]:
    """Only explicitly supplied metadata is considered a product title."""
    if file_path is None:
        return {}
    titles = {}
    with file_path.open(newline="", encoding="utf-8-sig") as source:
        for row in csv.DictReader(source):
            parent_asin = (row.get("parent_asin") or "").strip()
            title = (row.get("product_title") or "").strip()
            if parent_asin and title:
                titles[parent_asin] = title
    return titles


def source_records(path: Path):
    with path.open(encoding="utf-8") as source:
        for source_row, line in enumerate(source):
            if line.strip():
                yield source_row, json.loads(line)


def seed_library(source_path: Path = DEFAULT_SOURCE,
                 database_path: Path | None = None,
                 max_products: int = 20,
                 min_reviews: int = 10,
                 metadata_csv: Path | None = None) -> dict:
    """Select covered products, insert real reviews, and keep stable source IDs.

    Existing rows are not modified or deleted. If a source row changes but
    reuses the same source identifier, the UNIQUE constraint rejects it.
    """
    source_path = Path(source_path).resolve()
    if not source_path.is_file():
        raise FileNotFoundError(
            f"Missing {source_path}. Run the dataset acquisition notebook "
            "or supply --source with your own trusted JSONL."
        )
    if max_products < 1 or min_reviews < 1:
        raise ValueError("max_products and min_reviews must be positive")
    if source_path == DEFAULT_SOURCE.resolve():
        sampling_manifest = source_path.parent / "all_beauty_sampling_manifest.json"
        if sampling_manifest.is_file():
            expected = json.loads(sampling_manifest.read_text(encoding="utf-8"))
            if sha256_file(source_path) != expected["jsonl_sha256"]:
                raise ValueError("Original review sample does not match its SHA-256 manifest")

    counts = Counter(
        record["parent_asin"].strip()
        for _, record in source_records(source_path) if usable_review(record)
    )
    selected = [parent_asin for parent_asin, count in
                sorted(counts.items(), key=lambda item: (-item[1], item[0]))
                if count >= min_reviews][:max_products]
    if not selected:
        raise ValueError("No products meet the minimum review coverage")
    selected_set = set(selected)
    titles = read_verified_product_titles(metadata_csv)
    library = ProductLibrary(database_path)
    library.initialize()

    # One transaction prevents a partially seeded library on errors.
    with closing(library.connect()) as connection, connection:
        for parent_asin in selected:
            connection.execute(
                """INSERT INTO products(parent_asin, product_title, category, source_dataset)
                   VALUES (?, ?, ?, ?) ON CONFLICT(parent_asin) DO NOTHING""",
                (parent_asin, titles.get(parent_asin), "All_Beauty", SOURCE_ID),
            )
            if parent_asin in titles:
                # Update a title only when explicit metadata was provided.
                connection.execute(
                    "UPDATE products SET product_title=? WHERE parent_asin=?",
                    (titles[parent_asin], parent_asin),
                )

        for source_row, record in source_records(source_path):
            if not usable_review(record) or record["parent_asin"].strip() not in selected_set:
                continue
            # Content-derived ID; original user_id is deliberately not stored.
            canonical = json.dumps(record, sort_keys=True, ensure_ascii=False)
            review_id = "AB23-" + hashlib.sha256(
                f"{SOURCE_ID}|{source_row}|{canonical}".encode("utf-8")
            ).hexdigest()[:20]
            connection.execute(
                """INSERT INTO reviews(
                     review_id, parent_asin, asin, review_title, review_text, rating,
                     helpful_vote, verified_purchase, timestamp_ms, source_dataset, source_row)
                   VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                   ON CONFLICT(review_id) DO NOTHING""",
                (review_id, record["parent_asin"].strip(), record.get("asin"),
                 record.get("title"), record["text"], int(float(record["rating"])),
                 max(0, int(record.get("helpful_vote") or 0)),
                 int(bool(record.get("verified_purchase"))),
                 int(record["timestamp"]) if record.get("timestamp") is not None else None,
                 SOURCE_ID, source_row),
            )

    response = library.counts()
    response.update({
        "source": str(source_path),
        "source_sha256": sha256_file(source_path),
        "source_id": SOURCE_ID,
        "selected_parent_products": len(selected),
        "selected_sample_review_count": sum(counts[p] for p in selected),
        "database": str(library.database_path),
        "selection": f"top {max_products} with at least {min_reviews} nonempty reviews",
    })
    return response


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--source", type=Path, default=DEFAULT_SOURCE)
    parser.add_argument("--db", type=Path, default=DEFAULT_DATABASE_PATH)
    parser.add_argument("--max-products", type=int, default=20)
    parser.add_argument("--min-reviews", type=int, default=10)
    parser.add_argument("--metadata-csv", type=Path, help="Verified parent_asin,product_title CSV")
    args = parser.parse_args()
    outcome = seed_library(args.source, args.db, args.max_products,
                           args.min_reviews, args.metadata_csv)
    print("PRELOADED PRODUCT LIBRARY")
    for key, value in outcome.items():
        print(f"{key}: {value}")
    print("NOTE: review counts are from a sample, not the complete Amazon catalogue.")


if __name__ == "__main__":
    main()
