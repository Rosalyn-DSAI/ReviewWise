"""Validate UTF-8 CSV input without silently dropping invalid or duplicate records."""
import csv
import hashlib
import io
import re
from datetime import datetime, timezone
from backend.library.scoped_store import stable_id

MAX_CSV_BYTES = 8_000_000
MAX_ROWS = 20_000
REQUIRED = {"product_id", "review_text"}


def _alias(row, primary, legacy):
    first, second = row.get(primary, ""), row.get(legacy, "")
    if first.strip() and second.strip() and first.strip() != second.strip():
        raise ValueError(f"conflicting {primary} and {legacy}")
    return first if first.strip() else second


def prepare_csv(content, source):
    if not source.strip() or source != source.strip():
        raise ValueError("Enter a source name without outer whitespace.")
    if len(content.encode("utf-8")) > MAX_CSV_BYTES:
        raise ValueError("CSV exceeds 8 MB.")
    if "\x00" in content:
        raise ValueError("CSV must not contain NUL characters.")
    reader = csv.DictReader(io.StringIO(content.removeprefix("\ufeff"), newline=""), strict=True)
    products, reviews, errors, ids, duplicates = {}, [], [], set(), set()
    try:
        fields = reader.fieldnames or []
        if len(fields) != len(set(fields)) or any(not f or f != f.strip() for f in fields):
            raise ValueError("CSV headers must be unique and have no outer whitespace.")
        if not ({"product_id", "parent_asin"} & set(fields) and
                {"review_text", "text"} & set(fields)):
            raise ValueError("CSV needs product_id and review_text (legacy parent_asin and text also supported).")
        for index, row in enumerate(reader):
            if index >= MAX_ROWS:
                raise ValueError("CSV exceeds 20,000 reviews.")
            try:
                if None in row or any(v is None for v in row.values()):
                    raise ValueError("column count differs from the header")
                parent = _alias(row, "product_id", "parent_asin").strip()
                if not re.fullmatch(r"[A-Za-z0-9_-]{3,30}", parent):
                    raise ValueError("product_id must be 3–30 letters, digits, underscores or hyphens")
                text = _alias(row, "review_text", "text")
                if not text.strip() or len(text) > 10_000:
                    raise ValueError("review_text must contain 1 to 10,000 characters")
                rating_text = row.get("rating", "").strip()
                if rating_text and not re.fullmatch(r"[1-5](?:\.0+)?", rating_text):
                    raise ValueError("rating must be blank or a whole number from 1 to 5")
                rating = int(float(rating_text)) if rating_text else None
                title = row.get("product_name", "").strip() or None
                if title and len(title) > 500:
                    raise ValueError("product_name exceeds 500 characters")
                old_title = products.get(parent, {}).get("product_title")
                if old_title and title and old_title != title:
                    raise ValueError("conflicting product_name for the same product_id")
                rid = row.get("review_id", "").strip() or f"CSV-{index + 1}"
                if len(rid) > 200:
                    raise ValueError("review_id exceeds 200 characters")
                if rid in ids:
                    raise ValueError(f"duplicate review_id: {rid}")
                signature = (parent, " ".join(text.split()), rating)
                if signature in duplicates:
                    raise ValueError("duplicate product/text/rating record; remove or review the repeated row")
                votes = int(row.get("helpful_vote", "").strip() or "0")
                timestamp = row.get("timestamp", "").strip()
                timestamp = int(timestamp) if timestamp else None
                date = row.get("date", "").strip()
                if date:
                    parsed = datetime.fromisoformat(date.replace("Z", "+00:00"))
                    if parsed.tzinfo is None:
                        parsed = parsed.replace(tzinfo=timezone.utc)
                    dated_ms = int(parsed.timestamp() * 1000)
                    if timestamp is not None and timestamp != dated_ms:
                        raise ValueError("date and timestamp disagree")
                    timestamp = dated_ms
                verified = row.get("verified_purchase", "").strip().lower()
                if not 0 <= votes < 2**63 or (timestamp is not None and not 0 <= timestamp < 2**63):
                    raise ValueError("helpful_vote or date/timestamp is out of range")
                if verified not in ("", "0", "1", "true", "false"):
                    raise ValueError("verified_purchase must be true, false, 1 or 0")
                ids.add(rid)
                duplicates.add(signature)
                products[parent] = {"parent_asin": parent, "product_title": title or old_title,
                                    "category": "CSV import"}
                reviews.append({
                    "review_id": rid, "parent_asin": parent, "asin": row.get("asin") or None,
                    "review_title": row.get("title") or None, "review_text": text,
                    "rating": rating, "helpful_vote": votes,
                    "verified_purchase": int(verified in ("true", "1")), "timestamp_ms": timestamp,
                    "source_dataset": source, "source_row": index,
                })
            except (ValueError, OverflowError) as error:
                errors.append(f"Record {index + 1} (ending line {reader.line_num}): {error}.")
    except csv.Error as error:
        raise ValueError(f"Malformed CSV near line {reader.line_num}: {error}.") from error
    if errors:
        shown = "\n".join(errors[:30])
        raise ValueError(f"CSV rejected: {len(errors)} invalid record(s). No records imported.\n{shown}" +
                         ("\nOnly the first 30 errors are shown." if len(errors) > 30 else ""))
    if not reviews:
        raise ValueError("CSV must contain at least one review.")
    digest = hashlib.sha256(content.encode("utf-8")).hexdigest()
    scope = {"dataset_id": stable_id("D-CSV-", source),
             "batch_id": stable_id("B-CSV-", source, digest), "source_dataset": source}
    return scope, list(products.values()), reviews
