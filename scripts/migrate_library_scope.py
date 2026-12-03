"""Copy the legacy library into isolated tables with a consistent SQLite backup.

Dry run: python -m scripts.migrate_library_scope
Apply:   python -m scripts.migrate_library_scope --apply
Legacy data stays intact. Stop the backend and seed/import writers before apply.
"""
import argparse
from contextlib import closing
from datetime import datetime, timezone
import json
from pathlib import Path
import sqlite3
import uuid

from backend.library.store import DEFAULT_DATABASE_PATH
from backend.library.scoped_store import ScopedProductLibrary, create_schema, stable_id


def legacy_snapshot(c):
    products = [dict(r) for r in c.execute("SELECT * FROM products ORDER BY parent_asin")]
    reviews = [dict(r) for r in c.execute("SELECT * FROM reviews ORDER BY review_id")]
    owners = {p["parent_asin"]: p["source_dataset"] for p in products}
    for r in reviews:
        if owners.get(r["parent_asin"]) != r["source_dataset"]:
            raise ValueError("Legacy product/review source mismatch; reconcile before migration.")
    if c.execute("PRAGMA foreign_key_check").fetchall():
        raise ValueError("Database foreign-key validation failed.")
    return products, reviews


def apply_groups(c, library, products, reviews):
    results = []
    for source in sorted({p["source_dataset"] for p in products}):
        results.append(library._import_batch(
            c, stable_id("D-", "legacy-v1", source), stable_id("B-", "legacy-v1", source), source,
            [p for p in products if p["source_dataset"] == source],
            [r for r in reviews if r["source_dataset"] == source]))
    return results


def migrate(database_path, apply=False):
    path = Path(database_path).expanduser().resolve()
    if not path.is_file():
        raise FileNotFoundError("Existing legacy database required; no database was created.")
    library = ScopedProductLibrary(path)
    if not apply:
        # Dry run must not create directories, tables or a backup in the source database.
        with closing(sqlite3.connect(path.as_uri()+"?mode=ro", uri=True)) as source:
            with closing(sqlite3.connect(":memory:")) as c:
                source.backup(c)
                c.row_factory = sqlite3.Row
                c.execute("PRAGMA foreign_keys=ON")
                products, reviews = legacy_snapshot(c)
                with c:
                    c.execute("BEGIN IMMEDIATE")
                    create_schema(c)
                    groups = apply_groups(c, library, products, reviews)
        return {"mode": "dry_run", "legacy_products": len(products), "legacy_reviews": len(reviews),
                "scopes": groups, "backup": None}
    backup = path.with_name(path.name + ".backup-" +
                           datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ") + "-" + uuid.uuid4().hex[:8])
    # The CLI requires an offline database. Backup is consistent even with WAL present.
    with closing(sqlite3.connect(path.as_uri()+"?mode=ro", uri=True)) as source:
        with closing(sqlite3.connect(backup)) as target:
            source.backup(target)
    with closing(library.connect()) as c, c:
        c.execute("BEGIN IMMEDIATE")
        products, reviews = legacy_snapshot(c)
        create_schema(c)
        groups = apply_groups(c, library, products, reviews)
        if c.execute("PRAGMA foreign_key_check").fetchall():
            raise ValueError("Post-migration foreign-key validation failed.")
        # Verify full source rows, not only counts, before committing.
        if legacy_snapshot(c) != (products, reviews):
            raise ValueError("Legacy rows changed during migration.")
    return {"mode": "applied", "legacy_products": len(products), "legacy_reviews": len(reviews),
            "scopes": groups, "backup": str(backup)}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--db", type=Path, default=DEFAULT_DATABASE_PATH)
    parser.add_argument("--apply", action="store_true")
    args = parser.parse_args()
    print(json.dumps(migrate(args.db, args.apply), indent=2))


if __name__ == "__main__":
    main()
