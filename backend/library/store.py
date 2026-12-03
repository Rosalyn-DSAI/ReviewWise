"""SQLite storage for the preloaded ReviewWise product library.

The original Amazon review JSONL remains untouched. SQLite stores a curated
subset for browsing and future source-linked RAG; it does not train models.
"""
from __future__ import annotations

import os
from contextlib import closing
import sqlite3
from pathlib import Path

from backend.library.retrieval import keywords_for, rank_reviews

PROJECT_ROOT = Path(__file__).resolve().parents[2]
DEFAULT_DATABASE_PATH = PROJECT_ROOT / "data" / "application" / "reviewwise.sqlite3"

SCHEMA = """
CREATE TABLE IF NOT EXISTS products (
    parent_asin TEXT PRIMARY KEY,
    product_title TEXT,
    category TEXT NOT NULL,
    source_dataset TEXT NOT NULL,
    created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
);
CREATE TABLE IF NOT EXISTS reviews (
    review_id TEXT PRIMARY KEY,
    parent_asin TEXT NOT NULL REFERENCES products(parent_asin),
    asin TEXT,
    review_title TEXT,
    review_text TEXT NOT NULL CHECK(length(trim(review_text)) > 0),
    rating INTEGER NOT NULL CHECK(rating BETWEEN 1 AND 5),
    helpful_vote INTEGER NOT NULL DEFAULT 0 CHECK(helpful_vote >= 0),
    verified_purchase INTEGER NOT NULL DEFAULT 0 CHECK(verified_purchase IN (0, 1)),
    timestamp_ms INTEGER,
    source_dataset TEXT NOT NULL,
    source_row INTEGER NOT NULL CHECK(source_row >= 0),
    UNIQUE(source_dataset, source_row)
);
CREATE INDEX IF NOT EXISTS idx_reviews_parent ON reviews(parent_asin);
CREATE INDEX IF NOT EXISTS idx_reviews_parent_rating ON reviews(parent_asin, rating);
CREATE INDEX IF NOT EXISTS idx_reviews_parent_date ON reviews(parent_asin, timestamp_ms DESC);
"""


class ProductLibrary:
    """Small synchronous repository; connections are scoped to each operation."""

    def __init__(self, database_path: Path | str | None = None):
        location = database_path or os.environ.get("REVIEWWISE_DB_PATH") or DEFAULT_DATABASE_PATH
        self.database_path = Path(location).expanduser().resolve()

    def connect(self) -> sqlite3.Connection:
        # The parent directory is only created when the database is accessed.
        self.database_path.parent.mkdir(parents=True, exist_ok=True)
        connection = sqlite3.connect(self.database_path, timeout=10)
        connection.row_factory = sqlite3.Row
        connection.execute("PRAGMA foreign_keys = ON")
        connection.execute("PRAGMA busy_timeout = 10000")
        return connection

    def initialize(self) -> None:
        with closing(self.connect()) as connection:
            connection.executescript(SCHEMA)

    def counts(self) -> dict:
        with closing(self.connect()) as connection:
            products = connection.execute("SELECT COUNT(*) FROM products").fetchone()[0]
            reviews = connection.execute("SELECT COUNT(*) FROM reviews").fetchone()[0]
        return {"products": products, "reviews": reviews}

    def list_products(self, limit: int = 20, offset: int = 0, search: str = "") -> dict:
        # Parameters are always bound. The library never searches review text
        # as though it were verified product metadata.
        search_pattern = f"%{search.strip()}%"
        where = "WHERE p.parent_asin LIKE ? OR COALESCE(p.product_title, '') LIKE ?"
        parameters = (search_pattern, search_pattern)
        with closing(self.connect()) as connection:
            total = connection.execute(
                f"SELECT COUNT(*) FROM products p {where}", parameters
            ).fetchone()[0]
            rows = connection.execute(
                f"""SELECT p.parent_asin, p.product_title, p.category, p.source_dataset,
                           COUNT(r.review_id) AS review_count
                      FROM products p LEFT JOIN reviews r ON r.parent_asin = p.parent_asin
                      {where}
                     GROUP BY p.parent_asin
                     ORDER BY review_count DESC, p.parent_asin ASC
                     LIMIT ? OFFSET ?""",
                (*parameters, limit, offset),
            ).fetchall()
        return {"total_products": total, "limit": limit, "offset": offset,
                "products": [self._product(row) for row in rows]}

    @staticmethod
    def _product(row: sqlite3.Row) -> dict:
        title = row["product_title"]
        return {
            "parent_asin": row["parent_asin"],
            "display_name": title or f"Amazon product {row['parent_asin']}",
            "product_title": title,  # Null means metadata has not been verified.
            "category": row["category"],
            "review_count": row["review_count"],
            "source_dataset": row["source_dataset"],
        }

    def get_product(self, parent_asin: str) -> dict | None:
        with closing(self.connect()) as connection:
            row = connection.execute(
                """SELECT p.parent_asin, p.product_title, p.category, p.source_dataset,
                          COUNT(r.review_id) AS review_count
                     FROM products p LEFT JOIN reviews r ON r.parent_asin=p.parent_asin
                    WHERE p.parent_asin=? GROUP BY p.parent_asin""",
                (parent_asin,),
            ).fetchone()
        return self._product(row) if row else None

    def get_reviews(self, parent_asin: str, limit: int = 50, offset: int = 0,
                    sort_by: str = "recent") -> dict:
        # Only choose from fixed trusted SQL order clauses.
        ordering = {
            "recent": "timestamp_ms DESC, review_id ASC",
            "helpful": "helpful_vote DESC, timestamp_ms DESC, review_id ASC",
        }[sort_by]
        with closing(self.connect()) as connection:
            total = connection.execute(
                "SELECT COUNT(*) FROM reviews WHERE parent_asin=?", (parent_asin,)
            ).fetchone()[0]
            rows = connection.execute(
                f"""SELECT review_id, parent_asin, asin, review_title, review_text,
                           rating, helpful_vote, verified_purchase, timestamp_ms,
                           source_dataset, source_row
                      FROM reviews WHERE parent_asin=? ORDER BY {ordering}
                      LIMIT ? OFFSET ?""",
                (parent_asin, limit, offset),
            ).fetchall()
        return {"total_reviews": total, "limit": limit, "offset": offset,
                "reviews": [dict(row) | {"verified_purchase": bool(row["verified_purchase"])}
                            for row in rows]}

    # Search within one product and source without changing original text or schema.
    def search_reviews(
        self, parent_asin: str, source_dataset: str,
        question: str, limit: int = 5,
    ) -> dict:
        """Return source-linked evidence using exact English token overlap."""
        if not isinstance(question, str) or not question.strip():
            raise ValueError("Question must be a nonempty string.")
        if len(question) > 500:
            raise ValueError("Question must not exceed 500 characters.")
        if isinstance(limit, bool) or not isinstance(limit, int) or not 1 <= limit <= 20:
            raise ValueError("Limit must be an integer between 1 and 20.")
        if not isinstance(source_dataset, str) or not source_dataset.strip():
            raise ValueError("Source dataset must be a nonempty string.")

        product = self.get_product(parent_asin)
        if product is None or product["source_dataset"] != source_dataset:
            raise LookupError("Product not found in the requested source.")

        keywords = keywords_for(question)

        # Filter scope with bound SQL parameters before searching all eligible reviews.
        with closing(self.connect()) as connection:
            rows = connection.execute(
                """SELECT review_id, parent_asin, review_text,
                          source_dataset, source_row
                     FROM reviews
                    WHERE parent_asin = ? AND source_dataset = ?""",
                (parent_asin, source_dataset),
            ).fetchall()

        matches = rank_reviews(rows, keywords)
        evidence = matches[:limit]
        return {
            "parent_asin": parent_asin,
            "source_dataset": source_dataset,
            "question": question.strip(),
            "method": "exact_token_overlap",
            "score_basis": "number_of_distinct_query_terms_matched",
            "keywords": keywords,
            "searched_reviews": len(rows),
            "matched_reviews": len(matches),
            "returned_reviews": len(evidence),
            "limit": limit,
            "status": "matches_found" if matches else "no_keyword_matches",
            "evidence": evidence,
            "limitations": (
                "Exact English token matching only; no synonym, stemming or semantic "
                "matching. Keyword matches do not establish relevance or a complaint. "
                "No keyword matches does not prove that no relevant evidence exists. "
                "Counts cover only this local sample, not complaint prevalence. "
                "This endpoint supports the existing preloaded library only; "
                "multi-import dataset identity is not implemented."
            ),
        }


    def rating_summary(self, parent_asin: str) -> dict:
        with closing(self.connect()) as connection:
            row = connection.execute(
                """SELECT COUNT(*) AS total_reviews,
                          SUM(CASE WHEN rating <= 2 THEN 1 ELSE 0 END) AS negative,
                          SUM(CASE WHEN rating = 3 THEN 1 ELSE 0 END) AS three_star,
                          SUM(CASE WHEN rating >= 4 THEN 1 ELSE 0 END) AS positive,
                          SUM(verified_purchase) AS verified_purchases,
                          AVG(rating) AS mean_rating
                     FROM reviews WHERE parent_asin=?""", (parent_asin,)
            ).fetchone()
            star_rows = connection.execute(
                "SELECT rating, COUNT(*) AS n FROM reviews WHERE parent_asin=? GROUP BY rating",
                (parent_asin,),
            ).fetchall()
        return {
            "parent_asin": parent_asin,
            "basis": "observed_star_ratings_not_model_predictions",
            "total_reviews": row["total_reviews"],
            "negative_1_2_stars": row["negative"] or 0,
            "three_star": row["three_star"] or 0,
            "positive_4_5_stars": row["positive"] or 0,
            "verified_purchases": row["verified_purchases"] or 0,
            "mean_rating": round(row["mean_rating"], 2) if row["mean_rating"] is not None else None,
            "star_counts": {str(star): next((x["n"] for x in star_rows
                                               if x["rating"] == star), 0) for star in range(1, 6)},
            "coverage_note": (
                "Based only on reviews preloaded from a sampled dataset. "
                "This is not the product's full Amazon review history."
            ),
        }
