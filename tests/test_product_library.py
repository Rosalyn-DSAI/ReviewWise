"""Isolated SQLite and API tests; no external requests or model training."""
import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import Mock

from fastapi.testclient import TestClient

from backend.main import app, get_sentiment_service
from backend.library.api import get_product_library
from backend.library.store import ProductLibrary
from scripts.seed_product_library import seed_library


class ProductLibraryTests(unittest.TestCase):
    def setUp(self):
        self.tempdir = tempfile.TemporaryDirectory()
        temp = Path(self.tempdir.name)
        self.source = temp / "source.jsonl"
        records = [
            {"parent_asin": "PARENT-A", "asin": "VARIANT-A", "title": "Great", "text": "Works really well",
             "rating": 5.0, "timestamp": 100000, "helpful_vote": 2, "verified_purchase": True, "user_id": "private-user-a"},
            {"parent_asin": "PARENT-A", "asin": "VARIANT-A", "title": "Not great", "text": "It broke quickly",
             "rating": 1.0, "timestamp": 120000, "helpful_vote": 5, "verified_purchase": False, "user_id": "private-user-b"},
            {"parent_asin": "PARENT-A", "asin": "VARIANT-A", "title": "Medium", "text": "It is okay",
             "rating": 3.0, "timestamp": 130000, "helpful_vote": 0, "verified_purchase": True},
            {"parent_asin": "PARENT-B", "asin": "VARIANT-B", "title": "Fine", "text": "Easy to use",
             "rating": 4.0, "timestamp": 50000, "helpful_vote": 1, "verified_purchase": True},
            {"parent_asin": "PARENT-B", "asin": "VARIANT-B", "title": "Empty", "text": "  ",
             "rating": 5.0, "timestamp": 70000, "helpful_vote": 0, "verified_purchase": True},
        ]
        self.source.write_text("\n".join(json.dumps(r) for r in records) + "\n", encoding="utf-8")
        self.library = ProductLibrary(temp / "reviewwise.sqlite3")
        self.expected_a = 3
        seed_library(self.source, self.library.database_path, max_products=3, min_reviews=1)
        self.client = TestClient(app)
        app.dependency_overrides[get_product_library] = lambda: self.library

    def tearDown(self):
        self.client.close()
        app.dependency_overrides.clear()
        self.tempdir.cleanup()

    def test_idempotent_seed_and_genuine_source_data(self):
        counts = self.library.counts()
        self.assertEqual(counts, {"products": 2, "reviews": 4})
        seed_library(self.source, self.library.database_path, max_products=3, min_reviews=1)
        self.assertEqual(self.library.counts(), counts)
        # A source account ID must not be copied into SQLite.
        review = self.library.get_reviews("PARENT-A", limit=10)["reviews"][0]
        self.assertIn("review_id", review)
        self.assertIn("source_row", review)
        self.assertNotIn("user_id", review)
        self.assertTrue(review["review_id"].startswith("AB23-"))

    def test_product_list_metadata_and_pagination(self):
        response = self.client.get("/products", params={"limit": 1})
        self.assertEqual(response.status_code, 200)
        data = response.json()
        self.assertEqual(data["total_products"], 2)
        self.assertEqual(len(data["products"]), 1)
        self.assertEqual(data["products"][0]["parent_asin"], "PARENT-A")
        self.assertIsNone(data["products"][0]["product_title"])
        self.assertEqual(data["products"][0]["review_count"], 3)
        second = self.client.get("/products", params={"limit": 1, "offset": 1})
        self.assertEqual(second.json()["products"][0]["parent_asin"], "PARENT-B")
        self.assertEqual(self.client.get("/products", params={"limit": 0}).status_code, 422)
        self.assertEqual(self.client.get("/products", params={"limit": 500}).status_code, 422)

    def test_lookup_review_provenance_and_missing_product(self):
        self.assertEqual(self.client.get("/products/PARENT-A").status_code, 200)
        self.assertEqual(self.client.get("/products/UNKNOWN").status_code, 404)
        self.assertEqual(self.client.get("/products/UNKNOWN/reviews").status_code, 404)
        reviews = self.client.get("/products/PARENT-A/reviews", params={"sort_by": "helpful"}).json()
        self.assertEqual(reviews["total_reviews"], 3)
        self.assertEqual(reviews["reviews"][0]["helpful_vote"], 5)
        self.assertEqual(reviews["reviews"][0]["review_text"], "It broke quickly")
        self.assertEqual(self.client.get("/products/PARENT-A/reviews", params={"sort_by": "invalid"}).status_code, 422)

    def test_rating_summary_is_not_model_sentiment(self):
        response = self.client.get("/products/PARENT-A/summary")
        self.assertEqual(response.status_code, 200)
        summary = response.json()
        self.assertEqual(summary["negative_1_2_stars"], 1)
        self.assertEqual(summary["positive_4_5_stars"], 1)
        self.assertEqual(summary["three_star"], 1)
        self.assertIn("not_model", summary["basis"])

    def test_library_status_without_using_model(self):
        response = self.client.get("/library/health")
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json()["reviews"], 4)

    def test_model_sentiment_uses_review_ids_and_is_bounded(self):
        fake = Mock()
        fake.predict.side_effect = lambda txt: {
            "sentiment": "negative" if "broke" in txt else "positive",
            "predicted_label": 0 if "broke" in txt else 1,
        }
        app.dependency_overrides[get_sentiment_service] = lambda: fake
        result = self.client.get("/products/PARENT-A/sentiment")
        self.assertEqual(result.status_code, 200)
        body = result.json()
        self.assertEqual(body["predicted_positive"], 2)
        self.assertEqual(body["predicted_negative"], 1)
        self.assertEqual(body["processed_reviews"], 3)
        self.assertEqual(len(body["review_predictions"]), 3)
        self.assertTrue(all("review_id" in entry for entry in body["review_predictions"]))
        self.assertEqual(fake.predict.call_count, 3)

    def test_changed_source_record_does_not_silently_overwrite(self):
        original = self.source.read_text(encoding="utf-8")
        self.source.write_text(original.replace("Works really well", "Works perfectly"), encoding="utf-8")
        with self.assertRaises(Exception):
            seed_library(self.source, self.library.database_path, max_products=3, min_reviews=1)
        # Rollback keeps the original library intact.
        self.assertEqual(self.library.counts()["reviews"], 4)


if __name__ == "__main__":
    unittest.main()
