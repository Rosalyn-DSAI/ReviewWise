"""Explicit local import of trusted Amazon-format JSONL into an immutable batch.

No CSV upload, external requests, model training, or legacy-table writes.
"""
import argparse
import hashlib
import json
from pathlib import Path

from backend.library.store import DEFAULT_DATABASE_PATH
from backend.library.scoped_store import ScopedProductLibrary
from scripts.seed_product_library import usable_review


def import_jsonl(source, db, dataset_id, batch_id, source_dataset):
    source = Path(source)
    raw = source.read_bytes()
    products, reviews, skipped = {}, [], 0
    for index, line in enumerate(raw.decode("utf-8-sig").splitlines()):
        if not line.strip():
            continue
        record = json.loads(line)
        if not isinstance(record, dict):
            raise ValueError(f"Source row {index} is not an object.")
        if not usable_review(record):
            skipped += 1
            continue
        parent = record["parent_asin"].strip()
        products[parent] = {"parent_asin": parent, "product_title": None,
                            "category": "All_Beauty", "created_at": None}
        canonical = json.dumps(record, sort_keys=True, ensure_ascii=False)
        rid = "AB23-"+hashlib.sha256(f"{source_dataset}|{index}|{canonical}".encode()).hexdigest()[:20]
        reviews.append({"review_id": rid, "parent_asin": parent, "asin": record.get("asin"),
                        "review_title": record.get("title"), "review_text": record["text"],
                        "rating": int(float(record["rating"])),
                        "helpful_vote": max(0, int(record.get("helpful_vote") or 0)),
                        "verified_purchase": int(bool(record.get("verified_purchase"))),
                        "timestamp_ms": int(record["timestamp"]) if record.get("timestamp") is not None else None,
                        "source_dataset": source_dataset, "source_row": index})
    library = ScopedProductLibrary(db)
    result = library.import_batch(dataset_id, batch_id, source_dataset, list(products.values()), reviews)
    return result | {"raw_source_sha256": hashlib.sha256(raw).hexdigest(), "skipped_rows": skipped}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--source", type=Path, required=True)
    parser.add_argument("--db", type=Path, default=DEFAULT_DATABASE_PATH)
    parser.add_argument("--dataset-id", required=True)
    parser.add_argument("--batch-id", required=True)
    parser.add_argument("--source-dataset", required=True)
    args = parser.parse_args()
    print(json.dumps(import_jsonl(args.source, args.db, args.dataset_id, args.batch_id, args.source_dataset), indent=2))


if __name__ == "__main__":
    main()
