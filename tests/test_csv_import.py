import tempfile
import unittest
from pathlib import Path

from fastapi import FastAPI
from fastapi.testclient import TestClient

from backend.library.scoped_api import get_scoped_library, router
from backend.library.scoped_store import ScopedProductLibrary
from scripts.import_catalog_titles import import_titles


class CsvImportTests(unittest.TestCase):
    def test_preview_commit_retry_and_catalog_metadata(self):
        with tempfile.TemporaryDirectory() as folder:
            library = ScopedProductLibrary(Path(folder) / "reviewwise.sqlite3")
            library.initialize()
            app = FastAPI()
            app.include_router(router)
            app.dependency_overrides[get_scoped_library] = lambda: library
            client = TestClient(app)
            payload = {"source": "Test CSV", "content": 'parent_asin,text,rating\nABC,"Pump, works",5\n'}
            preview = client.post("/csv-import/preview", json=payload)
            self.assertEqual(preview.status_code, 200)
            self.assertEqual(library.list_datasets(), [])
            scope = preview.json()
            confirmation = payload | {"confirmed_batch_id": scope["batch_id"]}
            changed = confirmation | {"content": payload["content"].replace("works", "breaks")}
            self.assertEqual(client.post("/csv-import/commit", json=changed).status_code, 409)
            self.assertTrue(client.post("/csv-import/commit", json=confirmation).json()["created"])
            bad_rating = payload | {"content": payload["content"].replace(",5", ",7")}
            self.assertEqual(client.post("/csv-import/preview", json=bad_rating).status_code, 422)

            dataset, batch = scope["dataset_id"], scope["batch_id"]
            product = library.list_scoped_products(dataset, batch)["products"][0]
            reviews = library.get_scoped_reviews(dataset, product["product_pk"], batch)
            self.assertEqual(reviews["reviews"][0]["review_text"], "Pump, works")
            catalog = Path(folder) / "titles.csv"
            catalog.write_text("parent_asin,product_title,source_url\nABC,Sample title,https://example.test/abc\n",
                               encoding="utf-8")
            self.assertEqual(import_titles(library, dataset, catalog), 1)
            updated = library.get_scoped_product(dataset, product["product_pk"], batch)
            self.assertEqual(updated["display_name"], "Sample title")
            self.assertEqual(updated["catalog_source_url"], "https://example.test/abc")
            self.assertFalse(client.post("/csv-import/commit", json=confirmation).json()["created"])
            self.assertEqual(len(library.list_batches(dataset)), 1)
