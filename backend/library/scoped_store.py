"""Additive dataset/product/batch storage. Legacy tables remain independent."""
from contextlib import closing
import hashlib
import json
import sqlite3

from backend.library.store import ProductLibrary
from backend.library.retrieval import keywords_for, rank_reviews


class ScopeConflict(ValueError):
    """An immutable identity was reused with different content."""


SCOPED_SCHEMA = """
CREATE TABLE IF NOT EXISTS rw_datasets (
    dataset_id TEXT PRIMARY KEY,
    source_dataset TEXT NOT NULL,
    created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
    UNIQUE(dataset_id, source_dataset)
);
CREATE TABLE IF NOT EXISTS rw_batches (
    batch_id TEXT PRIMARY KEY,
    dataset_id TEXT NOT NULL REFERENCES rw_datasets(dataset_id),
    content_sha256 TEXT NOT NULL,
    created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
    UNIQUE(batch_id, dataset_id)
);
CREATE TABLE IF NOT EXISTS rw_products (
    product_pk TEXT PRIMARY KEY,
    dataset_id TEXT NOT NULL REFERENCES rw_datasets(dataset_id),
    parent_asin TEXT NOT NULL,
    product_title TEXT,
    category TEXT NOT NULL,
    created_at TEXT,
    UNIQUE(dataset_id, parent_asin),
    UNIQUE(product_pk, dataset_id)
);
CREATE TABLE IF NOT EXISTS rw_batch_products (
    batch_id TEXT NOT NULL,
    dataset_id TEXT NOT NULL,
    product_pk TEXT NOT NULL,
    PRIMARY KEY(batch_id, product_pk),
    FOREIGN KEY(batch_id, dataset_id) REFERENCES rw_batches(batch_id, dataset_id),
    FOREIGN KEY(product_pk, dataset_id) REFERENCES rw_products(product_pk, dataset_id),
    UNIQUE(batch_id, dataset_id, product_pk)
);
CREATE TABLE IF NOT EXISTS rw_reviews (
    review_pk TEXT PRIMARY KEY,
    review_id TEXT NOT NULL,
    dataset_id TEXT NOT NULL,
    product_pk TEXT NOT NULL,
    batch_id TEXT NOT NULL,
    asin TEXT,
    review_title TEXT,
    review_text TEXT NOT NULL CHECK(length(trim(review_text)) > 0),
    rating INTEGER CHECK(rating BETWEEN 1 AND 5),
    helpful_vote INTEGER NOT NULL DEFAULT 0 CHECK(helpful_vote >= 0),
    verified_purchase INTEGER NOT NULL DEFAULT 0 CHECK(verified_purchase IN (0, 1)),
    timestamp_ms INTEGER,
    source_dataset TEXT NOT NULL,
    source_row INTEGER NOT NULL CHECK(source_row >= 0),
    UNIQUE(batch_id, review_id),
    UNIQUE(batch_id, source_dataset, source_row),
    FOREIGN KEY(dataset_id, source_dataset) REFERENCES rw_datasets(dataset_id, source_dataset),
    FOREIGN KEY(batch_id, dataset_id, product_pk)
        REFERENCES rw_batch_products(batch_id, dataset_id, product_pk)
);
CREATE TABLE IF NOT EXISTS rw_catalog_titles (
    product_pk TEXT PRIMARY KEY REFERENCES rw_products(product_pk),
    product_title TEXT NOT NULL,
    source_url TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS rw_review_scope ON rw_reviews(dataset_id, product_pk, batch_id);
"""
PRODUCT_FIELDS = ("parent_asin", "product_title", "category", "created_at")
REVIEW_FIELDS = ("review_id", "parent_asin", "asin", "review_title", "review_text",
                 "rating", "helpful_vote", "verified_purchase", "timestamp_ms",
                 "source_dataset", "source_row")


def stable_id(prefix: str, *values: str) -> str:
    return prefix + hashlib.sha256(json.dumps(values, ensure_ascii=False).encode()).hexdigest()[:32]


def identifier(value: str, name: str) -> str:
    if not isinstance(value, str) or not value.strip() or len(value) > 200 or value != value.strip():
        raise ValueError(f"{name} must contain 1 to 200 characters without outer whitespace.")
    return value


def create_schema(connection):
    # Execute individual DDL statements inside the caller's transaction.
    for statement in SCOPED_SCHEMA.split(";"):
        if statement.strip():
            connection.execute(statement)


def normalized_bundle(products, reviews):
    products = [{k: p.get(k) for k in PRODUCT_FIELDS} for p in products]
    reviews = [{k: r.get(k) for k in REVIEW_FIELDS} for r in reviews]
    return {"products": sorted(products, key=lambda p: p["parent_asin"]),
            "reviews": sorted(reviews, key=lambda r: r["review_id"])}


def bundle_hash(bundle):
    return hashlib.sha256(json.dumps(bundle, sort_keys=True, ensure_ascii=False,
                                     separators=(",", ":")).encode()).hexdigest()


class ScopedProductLibrary:
    def __init__(self, database_path=None):
        self._connection_factory = ProductLibrary(database_path)
        self.database_path = self._connection_factory.database_path

    def connect(self):
        return self._connection_factory.connect()

    def initialize(self):
        with closing(self.connect()) as c:
            # SQLite requires a rebuild to relax NOT NULL. Disable FK enforcement
            # only on this migration connection, then verify all links before commit.
            info = c.execute("PRAGMA table_info(rw_reviews)").fetchall()
            if any(row[1] == "rating" and row[3] for row in info):
                # A SQLite backup is consistent even when WAL mode is in use.
                import sqlite3
                from uuid import uuid4
                backup_path = str(self.database_path) + ".before_optional_rating_" + uuid4().hex[:8] + ".bak"
                with closing(sqlite3.connect(backup_path)) as backup:
                    c.backup(backup)
            c.execute("PRAGMA foreign_keys=OFF")
            try:
                c.execute("BEGIN IMMEDIATE")
                info = c.execute("PRAGMA table_info(rw_reviews)").fetchall()
                if any(row[1] == "rating" and row[3] for row in info):
                    ddl = c.execute("SELECT sql FROM sqlite_master WHERE name='rw_reviews'").fetchone()[0]
                    import re
                    ddl = re.sub(r"rating\s+INTEGER\s+NOT\s+NULL", "rating INTEGER", ddl, flags=re.I)
                    ddl = ddl.replace("CREATE TABLE rw_reviews", "CREATE TABLE rw_reviews_nullable", 1)
                    ddl = ddl.replace('CREATE TABLE "rw_reviews"', 'CREATE TABLE rw_reviews_nullable', 1)
                    if "rw_reviews_nullable" not in ddl:
                        raise RuntimeError("Unexpected review schema; migration stopped")
                    extra = c.execute("SELECT sql FROM sqlite_master WHERE tbl_name='rw_reviews' "
                                      "AND type IN ('index','trigger') AND sql IS NOT NULL").fetchall()
                    c.execute(ddl)
                    c.execute("INSERT INTO rw_reviews_nullable SELECT * FROM rw_reviews")
                    c.execute("DROP TABLE rw_reviews")
                    c.execute("ALTER TABLE rw_reviews_nullable RENAME TO rw_reviews")
                    for row in extra:
                        c.execute(row[0])
                create_schema(c)
                if c.execute("PRAGMA foreign_key_check").fetchone():
                    raise RuntimeError("Foreign key check failed; migration rolled back")
                c.commit()
            except Exception:
                c.rollback()
                raise
            finally:
                c.execute("PRAGMA foreign_keys=ON")

    def list_datasets(self):
        with closing(self.connect()) as c:
            return [dict(r) for r in c.execute(
                "SELECT dataset_id,source_dataset,created_at FROM rw_datasets ORDER BY dataset_id")]

    def list_batches(self, dataset_id):
        with closing(self.connect()) as c:
            if not c.execute("SELECT 1 FROM rw_datasets WHERE dataset_id=?", (dataset_id,)).fetchone():
                raise LookupError("Dataset not found.")
            return [dict(r) for r in c.execute(
                "SELECT batch_id,dataset_id,content_sha256,created_at FROM rw_batches "
                "WHERE dataset_id=? ORDER BY batch_id", (dataset_id,))]

    def _require_batch(self, c, dataset_id, batch_id):
        if not c.execute("SELECT 1 FROM rw_batches WHERE dataset_id=? AND batch_id=?",
                         (dataset_id, batch_id)).fetchone():
            raise LookupError("Batch not found in the requested dataset.")

    def _product(self, c, dataset_id, product_pk, batch_id):
        self._require_batch(c, dataset_id, batch_id)
        row = c.execute(
            """SELECT p.*,d.source_dataset,b.batch_id,
                      t.product_title AS catalog_title,t.source_url AS catalog_source_url,
                      (SELECT COUNT(*) FROM rw_reviews r
                       WHERE r.dataset_id=p.dataset_id AND r.product_pk=p.product_pk
                         AND r.batch_id=b.batch_id) AS review_count
                 FROM rw_products p JOIN rw_datasets d USING(dataset_id)
                 JOIN rw_batch_products b USING(dataset_id,product_pk)
                 LEFT JOIN rw_catalog_titles t USING(product_pk)
                WHERE p.dataset_id=? AND p.product_pk=? AND b.batch_id=?""",
            (dataset_id, product_pk, batch_id)).fetchone()
        if row is None:
            raise LookupError("Product not found in the requested dataset and batch.")
        result = dict(row)
        result["product_title"] = result.pop("catalog_title") or result["product_title"]
        result["display_name"] = result["product_title"] or f"Amazon product {result['parent_asin']}"
        return result

    def get_scoped_product(self, dataset_id, product_pk, batch_id):
        with closing(self.connect()) as c:
            return self._product(c, dataset_id, product_pk, batch_id)

    def list_scoped_products(self, dataset_id, batch_id, limit=20, offset=0):
        if type(limit) is not int or not 1 <= limit <= 100 or type(offset) is not int or offset < 0:
            raise ValueError("Invalid pagination.")
        with closing(self.connect()) as c:
            self._require_batch(c, dataset_id, batch_id)
            pks = [r[0] for r in c.execute(
                "SELECT product_pk FROM rw_batch_products WHERE dataset_id=? AND batch_id=? ORDER BY product_pk",
                (dataset_id, batch_id))]
            products = [self._product(c, dataset_id, pk, batch_id) for pk in pks[offset:offset+limit]]
        return {"dataset_id": dataset_id, "batch_id": batch_id,
                "total_products": len(pks), "limit": limit, "offset": offset, "products": products}

    def _reviews(self, c, dataset_id, product_pk, batch_id):
        return c.execute(
            """SELECT r.*,p.parent_asin FROM rw_reviews r
                 JOIN rw_products p ON p.product_pk=r.product_pk AND p.dataset_id=r.dataset_id
                WHERE r.dataset_id=? AND r.product_pk=? AND r.batch_id=?
                ORDER BY r.timestamp_ms DESC,r.review_id ASC""",
            (dataset_id, product_pk, batch_id)).fetchall()

    def get_scoped_reviews(self, dataset_id, product_pk, batch_id, limit=50, offset=0):
        if type(limit) is not int or not 1 <= limit <= 100 or type(offset) is not int or offset < 0:
            raise ValueError("Invalid pagination.")
        with closing(self.connect()) as c:
            self._product(c, dataset_id, product_pk, batch_id)
            rows = self._reviews(c, dataset_id, product_pk, batch_id)
        return {"dataset_id": dataset_id, "product_pk": product_pk, "batch_id": batch_id,
                "total_reviews": len(rows), "limit": limit, "offset": offset,
                "reviews": [dict(r) | {"verified_purchase": bool(r["verified_purchase"])}
                            for r in rows[offset:offset+limit]]}

    def search_scoped_reviews(self, dataset_id, product_pk, batch_id, question, limit=5):
        if type(limit) is not int or not 1 <= limit <= 20:
            raise ValueError("Limit must be an integer between 1 and 20.")
        keywords = keywords_for(question)
        with closing(self.connect()) as c:
            product = self._product(c, dataset_id, product_pk, batch_id)
            rows = self._reviews(c, dataset_id, product_pk, batch_id)
        # Expose evidence fields only, not label-revealing predictive inputs.
        fields = ("review_pk", "review_id", "dataset_id", "product_pk", "batch_id",
                  "parent_asin", "review_text", "source_dataset", "source_row")
        matches = rank_reviews([{k: r[k] for k in fields} for r in rows], keywords)
        evidence = matches[:limit]
        return {"dataset_id": dataset_id, "product_pk": product_pk, "batch_id": batch_id,
                "parent_asin": product["parent_asin"], "source_dataset": product["source_dataset"],
                "question": question.strip(), "method": "exact_token_overlap",
                "score_basis": "number_of_distinct_query_terms_matched", "keywords": keywords,
                "searched_reviews": len(rows), "matched_reviews": len(matches),
                "returned_reviews": len(evidence), "limit": limit,
                "status": "matches_found" if matches else "no_keyword_matches", "evidence": evidence,
                "limitations": "Exact token matching only; no synonym, stemming or semantic matching. "
                "Keyword matches are not verified complaints, semantic relevance or issue prevalence. "
                "Counts cover only the specified dataset/product/batch sample. "
                "No matches does not prove that no relevant evidence exists."}

    def scoped_summary(self, dataset_id, product_pk, batch_id):
        with closing(self.connect()) as c:
            self._product(c, dataset_id, product_pk, batch_id)
            rows = self._reviews(c, dataset_id, product_pk, batch_id)
        stars = {str(i): sum(r["rating"] == i for r in rows) for i in range(1, 6)}
        return {"dataset_id": dataset_id, "product_pk": product_pk, "batch_id": batch_id,
                "basis": "observed_star_ratings_not_model_predictions", "total_reviews": len(rows),
                "star_counts": stars, "negative_1_2_stars": stars["1"]+stars["2"],
                "three_star": stars["3"], "positive_4_5_stars": stars["4"]+stars["5"],
                "rated_reviews": sum(r["rating"] is not None for r in rows),
                "unrated_reviews": sum(r["rating"] is None for r in rows),
                "mean_rating": (round(sum(r["rating"] for r in rows if r["rating"] is not None) /
                                      sum(r["rating"] is not None for r in rows), 2)
                                if any(r["rating"] is not None for r in rows) else None),
                "verified_purchases": sum(r["verified_purchase"] for r in rows),
                "coverage_note": "Specified local dataset/product/batch only; not full Amazon history."}

    def get_evidence(self, dataset_id, product_pk, batch_id, review_pk):
        with closing(self.connect()) as c:
            self._product(c, dataset_id, product_pk, batch_id)
            row = c.execute(
                """SELECT r.*,p.parent_asin FROM rw_reviews r JOIN rw_products p USING(product_pk,dataset_id)
                    WHERE r.dataset_id=? AND r.product_pk=? AND r.batch_id=? AND r.review_pk=?""",
                (dataset_id, product_pk, batch_id, review_pk)).fetchone()
        if row is None:
            raise LookupError("Review not found in the requested scope.")
        return dict(row) | {"verified_purchase": bool(row["verified_purchase"])}

    def import_batch(self, dataset_id, batch_id, source_dataset, products, reviews):
        """Trusted local write API, not an upload endpoint. Commit an immutable batch."""
        with closing(self.connect()) as c, c:
            c.execute("BEGIN IMMEDIATE")
            create_schema(c)
            return self._import_batch(c, dataset_id, batch_id, source_dataset, products, reviews)

    def _export_batch(self, c, dataset_id, batch_id):
        products = [dict(r) for r in c.execute(
            """SELECT p.* FROM rw_products p JOIN rw_batch_products b USING(product_pk,dataset_id)
                WHERE b.dataset_id=? AND b.batch_id=?""", (dataset_id, batch_id))]
        reviews = [dict(r) for r in c.execute(
            """SELECT r.*,p.parent_asin FROM rw_reviews r JOIN rw_products p USING(product_pk,dataset_id)
                WHERE r.dataset_id=? AND r.batch_id=?""", (dataset_id, batch_id))]
        return normalized_bundle(products, reviews)

    def _import_batch(self, c, dataset_id, batch_id, source_dataset, products, reviews):
        for value, name in [(dataset_id, "dataset_id"), (batch_id, "batch_id"),
                            (source_dataset, "source_dataset")]:
            identifier(value, name)
        dataset = c.execute("SELECT source_dataset FROM rw_datasets WHERE dataset_id=?", (dataset_id,)).fetchone()
        if dataset and dataset[0] != source_dataset:
            raise ScopeConflict("Dataset ID already belongs to another source.")
        bundle = normalized_bundle(products, reviews)
        if not bundle["products"]:
            raise ValueError("A batch must contain at least one product.")
        parents = [identifier(p["parent_asin"], "parent_asin") for p in bundle["products"]]
        if any(not 3 <= len(parent) <= 30 for parent in parents):
            raise ValueError("parent_asin must contain 3 to 30 characters.")
        if len(parents) != len(set(parents)):
            raise ValueError("Duplicate product identifier in batch.")
        for p in bundle["products"]:
            identifier(p["category"], "category")
            if p["product_title"] is not None and not isinstance(p["product_title"], str):
                raise ValueError("Product title must be text or null.")
        for r in bundle["reviews"]:
            identifier(r["review_id"], "review_id")
            if r["parent_asin"] not in parents or r["source_dataset"] != source_dataset:
                raise ValueError("Review does not belong to the supplied product/source scope.")
            if not isinstance(r["review_text"], str) or not r["review_text"].strip():
                raise ValueError("Review text must be nonempty.")
            for key, lower, upper in [("rating", 1, 5), ("helpful_vote", 0, None),
                                      ("verified_purchase", 0, 1), ("source_row", 0, None)]:
                value = r[key]
                if key == "rating" and value is None:
                    continue
                if type(value) is not int or value < lower or (upper is not None and value > upper):
                    raise ValueError(f"Invalid {key}.")
            if r["timestamp_ms"] is not None and type(r["timestamp_ms"]) is not int:
                raise ValueError("Invalid timestamp_ms.")
        ids = [r["review_id"] for r in bundle["reviews"]]
        locations = [r["source_row"] for r in bundle["reviews"]]
        if len(ids) != len(set(ids)) or len(locations) != len(set(locations)):
            raise ValueError("Duplicate review ID or source row in batch.")
        # Reuse existing product creation metadata for later batch imports.
        for p in bundle["products"]:
            old = c.execute("SELECT created_at FROM rw_products WHERE dataset_id=? AND parent_asin=?",
                            (dataset_id, p["parent_asin"])).fetchone()
            if old is not None and p["created_at"] is None:
                p["created_at"] = old[0]
        digest = bundle_hash(bundle)
        existing = c.execute("SELECT * FROM rw_batches WHERE batch_id=?", (batch_id,)).fetchone()
        if existing:
            if (existing["dataset_id"] != dataset_id or existing["content_sha256"] != digest or
                    bundle_hash(self._export_batch(c, dataset_id, batch_id)) != digest):
                raise ScopeConflict("Batch identity/content conflict; existing rows were not overwritten.")
            return {"dataset_id": dataset_id, "batch_id": batch_id, "products": len(parents),
                    "reviews": len(ids), "created": False, "content_sha256": digest}
        c.execute("INSERT OR IGNORE INTO rw_datasets(dataset_id,source_dataset) VALUES (?,?)",
                  (dataset_id, source_dataset))
        c.execute("INSERT INTO rw_batches(batch_id,dataset_id,content_sha256) VALUES (?,?,?)",
                  (batch_id, dataset_id, digest))
        for p in bundle["products"]:
            pk = stable_id("P-", dataset_id, p["parent_asin"])
            old = c.execute("SELECT * FROM rw_products WHERE dataset_id=? AND parent_asin=?",
                            (dataset_id, p["parent_asin"])).fetchone()
            if old and any(old[k] != p[k] for k in PRODUCT_FIELDS):
                raise ScopeConflict("Product metadata changed; use explicit reconciliation before importing.")
            c.execute("""INSERT OR IGNORE INTO rw_products(
                product_pk,dataset_id,parent_asin,product_title,category,created_at) VALUES (?,?,?,?,?,?)""",
                (pk, dataset_id, p["parent_asin"], p["product_title"], p["category"], p["created_at"]))
            c.execute("INSERT INTO rw_batch_products(batch_id,dataset_id,product_pk) VALUES (?,?,?)",
                      (batch_id, dataset_id, pk))
        for r in bundle["reviews"]:
            values = (stable_id("R-", batch_id, r["review_id"]), r["review_id"], dataset_id,
                      stable_id("P-", dataset_id, r["parent_asin"]), batch_id,
                      *[r[k] for k in REVIEW_FIELDS if k not in ("review_id", "parent_asin")])
            c.execute("""INSERT INTO rw_reviews(review_pk,review_id,dataset_id,product_pk,batch_id,
                asin,review_title,review_text,rating,helpful_vote,verified_purchase,timestamp_ms,
                source_dataset,source_row) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?)""", values)
        return {"dataset_id": dataset_id, "batch_id": batch_id, "products": len(parents),
                "reviews": len(ids), "created": True, "content_sha256": digest}
