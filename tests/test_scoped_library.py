"""Real SQLite migration, scope constraints and HTTP tests with temporary data."""
from contextlib import closing
import json
from pathlib import Path
import sqlite3
import tempfile
import unittest
from unittest.mock import Mock, patch

from fastapi import FastAPI
from fastapi.testclient import TestClient

from backend.library.store import ProductLibrary
from backend.library.scoped_store import ScopedProductLibrary, ScopeConflict, stable_id
from backend.library.scoped_api import get_scoped_library, router
from backend.investigations.scoped_api import router as graph_router
from backend.investigations.scoped_workflow import ScopedInvestigationRequest, run_scoped_investigation
from backend.investigations.api import get_model_provider
from scripts.migrate_library_scope import migrate
from scripts.import_scoped_library import import_jsonl


class ScopedLibraryTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.path = Path(temp.name)/"library.sqlite3"
        self.library = ScopedProductLibrary(self.path)
        self.library.initialize()
        self.products = [{"parent_asin": "SAME-ASIN", "product_title": None,
                          "category": "All_Beauty", "created_at": None}]
        self.text = "The bottle’s pump works.<br />Original &amp; intact."
        self.a = self.review("shared-id", self.text, 0, rating=5)
        self.b = self.review("shared-id", "The pump broke. B only.", 0, rating=1)
        # Same source label, parent identifier, review ID and source row, distinct datasets.
        self.library.import_batch("dataset-a", "batch-a1", "same-source", self.products, [self.a])
        self.library.import_batch("dataset-b", "batch-b1", "same-source", self.products, [self.b])
        self.pk_a = stable_id("P-", "dataset-a", "SAME-ASIN")
        self.pk_b = stable_id("P-", "dataset-b", "SAME-ASIN")
        self.app = FastAPI()
        self.app.include_router(router)
        self.app.include_router(graph_router)
        self.app.dependency_overrides[get_scoped_library] = lambda: self.library
        self.client = TestClient(self.app)
        self.addCleanup(self.client.close)
        self.payload = {"dataset_id": "dataset-a", "product_pk": self.pk_a,
                        "batch_id": "batch-a1", "question": "pump"}

    def review(self, rid, text, row, rating=5):
        return {"review_id": rid, "parent_asin": "SAME-ASIN", "asin": "CHILD-ASIN",
                "review_title": "Title", "review_text": text, "rating": rating,
                "helpful_vote": 0, "verified_purchase": 1, "timestamp_ms": 100,
                "source_dataset": "same-source", "source_row": row}

    def search(self, dataset="dataset-a", pk=None, batch="batch-a1", **params):
        return self.client.get(f"/datasets/{dataset}/products/{pk or self.pk_a}/reviews/search",
                               params={"batch_id": batch, "question": "pump"} | params)

    def post(self, **changes):
        return self.client.post("/investigations/scoped-preview", json=self.payload | changes)

    @patch("backend.investigations.gemini_summary.urlopen")
    @patch.dict("os.environ", {"GEMINI_API_KEY": "test-key"})
    def test_gemini_summary_uses_scoped_evidence_and_checks_citations(self, open_url):
        findings = [{"statement": "The pump works.", "review_id": "shared-id",
                     "excerpt": "pump works."}]
        body = open_url.return_value.__enter__.return_value
        def response():
            return json.dumps({"candidates": [{"finishReason": "STOP", "content": {
                "parts": [{"text": json.dumps({"findings": findings})}]
            }}]}).encode("utf-8")
        body.read.side_effect = lambda _: response()

        preview = self.post()
        self.assertEqual(preview.status_code, 200)
        open_url.assert_not_called()
        endpoint = "/investigations/scoped-summary"
        empty = self.client.post(endpoint, json=self.payload | {"question": "battery"})
        self.assertEqual(empty.json(), {"ai_summary": None})
        open_url.assert_not_called()

        summary = self.client.post(endpoint, json=self.payload | {"include_sentiment": True})
        self.assertEqual(summary.status_code, 200)
        self.assertEqual(summary.json()["ai_summary"]["findings"], findings)
        outbound = json.loads(open_url.call_args.args[0].data)
        evidence = json.loads(outbound["contents"][0]["parts"][0]["text"])
        self.assertEqual(evidence, {"question": "pump", "reviews": [
            {"review_id": "shared-id", "text": self.text},
        ]})
        findings[0]["excerpt"] = "The pump broke. B only."
        rejected = self.client.post(endpoint, json=self.payload)
        self.assertEqual(rejected.status_code, 503)
        self.assertIn("valid citations", rejected.json()["detail"])
        self.assertEqual(self.post().status_code, 200)

    def test_identical_external_identifiers_are_isolated(self):
        self.assertNotEqual(self.pk_a, self.pk_b)
        a = self.search().json()
        b = self.search("dataset-b", self.pk_b, "batch-b1").json()
        self.assertEqual(a["evidence"][0]["review_text"], self.text)
        self.assertEqual(b["evidence"][0]["review_text"], self.b["review_text"])
        self.assertNotEqual(a["evidence"][0]["review_pk"], b["evidence"][0]["review_pk"])
        self.assertEqual(a["searched_reviews"], 1)

    def test_same_dataset_multiple_batches_never_merge(self):
        self.library.import_batch("dataset-a", "batch-a2", "same-source", self.products, [self.b])
        self.assertEqual(self.search().json()["evidence"][0]["review_text"], self.text)
        self.assertEqual(self.search(batch="batch-a2").json()["evidence"][0]["review_text"], self.b["review_text"])
        self.assertEqual(self.search(batch="batch-a2").json()["searched_reviews"], 1)

    def test_product_and_batch_mismatches_return_404(self):
        for dataset, pk, batch in [("dataset-a", self.pk_b, "batch-a1"),
                                   ("dataset-a", self.pk_a, "batch-b1"),
                                   ("dataset-b", self.pk_a, "batch-b1")]:
            with self.subTest(dataset=dataset, pk=pk, batch=batch):
                self.assertEqual(self.search(dataset, pk, batch).status_code, 404)

    def test_missing_batch_and_invalid_query_are_rejected(self):
        url=f"/datasets/dataset-a/products/{self.pk_a}/reviews/search"
        self.assertEqual(self.client.get(url, params={"question":"pump"}).status_code, 422)
        for query in ["s", " ", "what do customers say"]:
            self.assertEqual(self.search(question=query).status_code, 422)

    def test_discovery_and_browsing_expose_explicit_scope(self):
        self.assertEqual(len(self.client.get("/datasets").json()["datasets"]), 2)
        batches=self.client.get("/datasets/dataset-a/batches").json()["batches"]
        self.assertEqual(batches[0]["batch_id"], "batch-a1")
        products=self.client.get("/datasets/dataset-a/products", params={"batch_id":"batch-a1"}).json()
        self.assertEqual(products["products"][0]["product_pk"], self.pk_a)
        path=f"/datasets/dataset-a/products/{self.pk_a}"
        self.assertEqual(self.client.get(path, params={"batch_id":"batch-a1"}).status_code, 200)
        reviews=self.client.get(path+"/reviews",params={"batch_id":"batch-a1"}).json()
        self.assertEqual(reviews["total_reviews"], 1)
        self.assertEqual(reviews["reviews"][0]["review_text"], self.text)

    def test_source_text_and_identity_can_be_reopened(self):
        item=self.search().json()["evidence"][0]
        url=f"/datasets/dataset-a/products/{self.pk_a}/reviews/{item['review_pk']}"
        response=self.client.get(url, params={"batch_id":"batch-a1"})
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json()["review_text"], self.text)
        self.assertEqual(response.json()["source_row"], 0)
        wrong=url.replace("dataset-a", "dataset-b").replace(self.pk_a,self.pk_b)
        self.assertEqual(self.client.get(wrong,params={"batch_id":"batch-b1"}).status_code,404)

    def test_statistics_use_exact_scope(self):
        for dataset,pk,batch,mean in [("dataset-a",self.pk_a,"batch-a1",5),
                                      ("dataset-b",self.pk_b,"batch-b1",1)]:
            result=self.client.get(f"/datasets/{dataset}/products/{pk}/summary",params={"batch_id":batch})
            self.assertEqual(result.json()["total_reviews"],1)
            self.assertEqual(result.json()["mean_rating"],mean)

    def test_import_is_idempotent_and_changed_content_rejected(self):
        r=self.library.import_batch("dataset-a","batch-a1","same-source",self.products,[self.a])
        self.assertFalse(r["created"])
        with self.assertRaises(ScopeConflict):
            self.library.import_batch("dataset-a","batch-a1","same-source",self.products,[self.b])
        self.assertEqual(self.search().json()["evidence"][0]["review_text"],self.text)

    def test_dataset_and_batch_identity_cannot_be_reassigned(self):
        for dataset,batch,source in [("dataset-a","new-batch","other-source"),
                                      ("dataset-b","batch-a1","same-source")]:
            with self.subTest(dataset=dataset,batch=batch):
                with self.assertRaises(ScopeConflict):
                    self.library.import_batch(dataset,batch,source,self.products,[self.a])

    def test_invalid_import_rolls_back_all_rows(self):
        bad=self.a | {"parent_asin":"NOT-IN-BUNDLE"}
        with self.assertRaises(ValueError):
            self.library.import_batch("new-dataset","new-batch","same-source",self.products,[bad])
        self.assertEqual(len(self.library.list_datasets()),2)
        with self.assertRaises(LookupError):self.library.list_batches("new-dataset")

    def test_duplicate_source_rows_rejected(self):
        with self.assertRaises(ValueError):
            self.library.import_batch("dataset-a","new-batch","same-source",self.products,
                                      [self.a,self.a | {"review_id":"different"}])

    def test_database_foreign_keys_prevent_cross_dataset_link(self):
        with closing(self.library.connect()) as c, c:
            with self.assertRaises(sqlite3.IntegrityError):
                c.execute("INSERT INTO rw_batch_products VALUES (?,?,?)",("batch-a1","dataset-a",self.pk_b))

    def test_database_foreign_keys_prevent_review_reparenting(self):
        with closing(self.library.connect()) as c, c:
            with self.assertRaises(sqlite3.IntegrityError):
                c.execute("UPDATE rw_reviews SET product_pk=? WHERE batch_id=?",(self.pk_b,"batch-a1"))

    def test_graph_retains_scope_on_retry_and_never_loads_model_unrequested(self):
        provider=Mock(side_effect=AssertionError("Must not load"))
        self.app.dependency_overrides[get_model_provider]=lambda:provider
        body=self.post(question="pumps").json()
        self.assertEqual(body["retry_count"],1)
        self.assertEqual(body["statistics"]["searched_reviews"],1)
        for attempt in body["retrieval_attempts"]:
            self.assertEqual(attempt["batch_id"],"batch-a1")
        self.assertEqual(body["evidence"][0]["dataset_id"],"dataset-a")
        provider.assert_not_called()

    def test_graph_sentiment_only_receives_scoped_text(self):
        model=Mock()
        model.predict.return_value={"predicted_label":1,"model_version":"fixture-model","negative_score":0.2,"positive_score":0.8}
        self.app.dependency_overrides[get_model_provider]=lambda:lambda:model
        body=self.post(include_sentiment=True).json()
        model.predict.assert_called_once_with(self.text)
        self.assertEqual(body["sentiment"]["count_denominator"],1)
        prediction=body["sentiment"]["review_predictions"][0]
        self.assertEqual(prediction["batch_id"],"batch-a1")
        self.assertIn("review_pk",prediction)
        self.assertEqual(prediction["negative_score"], 0.2)
        self.assertEqual(prediction["positive_score"], 0.8)
        self.assertEqual(prediction["model_version"], "fixture-model")

    def test_graph_rejects_cross_scope_before_model_call(self):
        provider=Mock()
        self.app.dependency_overrides[get_model_provider]=lambda:provider
        self.assertEqual(self.post(batch_id="batch-b1",include_sentiment=True).status_code,404)
        provider.assert_not_called()

    def test_graph_validates_required_scope_and_extra_fields(self):
        for change in [{"batch_id":" "},{"dataset_id":" "},{"limit":True},
                       {"include_sentiment":"true"},{"parent_asin":"SAME-ASIN"}]:
            with self.subTest(change=change):self.assertEqual(self.post(**change).status_code,422)
        self.assertEqual(self.client.post("/investigations/scoped-preview",json={}).status_code,422)

    def test_graph_has_no_business_persistence_or_cross_request_state(self):
        before=self.path.read_bytes()
        result=self.post().json()
        self.assertFalse(result["persisted"])
        self.assertFalse(result["llm_used"])
        empty=self.post(question="battery").json()
        self.assertEqual(empty["status"],"insufficient_evidence")
        self.assertEqual(empty["evidence"],[])
        self.assertEqual(self.path.read_bytes(),before)
        self.assertEqual(self.post().json(),result)

    def test_graph_stops_if_retriever_returns_wrong_batch(self):
        result=self.library.search_scoped_reviews("dataset-a",self.pk_a,"batch-a1","pump")
        result["evidence"][0]["batch_id"]="batch-b1"
        with patch.object(self.library,"search_scoped_reviews",return_value=result):
            with self.assertRaisesRegex(RuntimeError,"scope mismatch"):
                run_scoped_investigation(self.library,ScopedInvestigationRequest(**self.payload))

    def test_local_jsonl_import_uses_scoped_tables_only(self):
        path=self.path.parent/"new.jsonl"
        record={"parent_asin":"SAME-ASIN","text":"pump imported", "rating":5,"user_id":"private"}
        path.write_text(json.dumps(record)+"\n",encoding="utf-8")
        first=import_jsonl(path,self.path,"new","new-batch","new-source")
        self.assertTrue(first["created"])
        self.assertFalse(import_jsonl(path,self.path,"new","new-batch","new-source")["created"])
        pk=stable_id("P-","new","SAME-ASIN")
        item=self.library.get_scoped_reviews("new",pk,"new-batch")["reviews"][0]
        self.assertNotIn("user_id",item)
        self.assertEqual(self.search().json()["searched_reviews"],1)
        with closing(self.library.connect()) as c:
            self.assertIsNone(c.execute("SELECT name FROM sqlite_master WHERE name='products'").fetchone())


    def test_database_rejects_forged_source_label(self):
        with closing(self.library.connect()) as c, c:
            with self.assertRaises(sqlite3.IntegrityError):
                c.execute("UPDATE rw_reviews SET source_dataset='forged' WHERE batch_id='batch-a1'")

    def test_products_within_one_batch_are_isolated_including_empty_product(self):
        other = self.products[0] | {"parent_asin": "OTHER-ASIN"}
        empty = self.products[0] | {"parent_asin": "EMPTY-ASIN"}
        r = self.a | {"review_id": "second", "parent_asin": "OTHER-ASIN", "source_row": 1}
        self.library.import_batch("dataset-a", "many", "same-source",
                                  self.products+[other, empty], [self.a, r])
        self.assertEqual(self.search(batch="many").json()["searched_reviews"], 1)
        empty_pk = stable_id("P-", "dataset-a", "EMPTY-ASIN")
        result = self.library.search_scoped_reviews("dataset-a", empty_pk, "many", "pump")
        self.assertEqual(result["searched_reviews"], 0)
        self.assertEqual(result["evidence"], [])

    def test_product_metadata_conflict_rolls_back_new_batch(self):
        changed = [self.products[0] | {"product_title": "Unverified replacement"}]
        with self.assertRaises(ScopeConflict):
            self.library.import_batch("dataset-a", "conflict", "same-source", changed, [self.a])
        self.assertEqual(len(self.library.list_batches("dataset-a")), 1)

    def test_limit_changes_return_count_not_population(self):
        second = self.review("second", "pump pump pump", 1)
        self.library.import_batch("dataset-a", "two", "same-source", self.products, [self.a, second])
        result = self.search(batch="two", limit=1).json()
        self.assertEqual(result["searched_reviews"], 2)
        self.assertEqual(result["matched_reviews"], 2)
        self.assertEqual(result["returned_reviews"], 1)
        self.assertEqual(result["evidence"][0]["score"], 1)

    def test_graph_model_failure_returns_503(self):
        self.app.dependency_overrides[get_model_provider] = lambda: Mock(side_effect=RuntimeError("offline"))
        self.assertEqual(self.post(include_sentiment=True).status_code, 503)



class MigrationTests(unittest.TestCase):
    def setUp(self):
        temp=tempfile.TemporaryDirectory();self.addCleanup(temp.cleanup)
        self.path=Path(temp.name)/"legacy.sqlite3"
        self.old=ProductLibrary(self.path);self.old.initialize()
        with closing(self.old.connect()) as c,c:
            c.execute("INSERT INTO products(parent_asin,category,source_dataset) VALUES ('PARENT-A','All_Beauty','source')")
            c.execute("""INSERT INTO reviews(review_id,parent_asin,review_title,review_text,rating,
                       helpful_vote,verified_purchase,timestamp_ms,source_dataset,source_row)
                       VALUES ('old-id','PARENT-A','Title','Raw<br />pump &amp; text',2,7,1,123,'source',9)""")

    def snapshot(self,path=None):
        with closing(sqlite3.connect(path or self.path)) as c:
            return ([tuple(r) for r in c.execute('SELECT * FROM products')],
                    [tuple(r) for r in c.execute('SELECT * FROM reviews')])

    def test_dry_run_makes_no_source_writes_or_backup(self):
        before=self.path.read_bytes()
        result=migrate(self.path)
        self.assertEqual(result["mode"],"dry_run")
        self.assertEqual(self.path.read_bytes(),before)
        self.assertEqual(list(self.path.parent.glob('*.backup-*')),[])

    def test_apply_preserves_every_legacy_field_and_backup(self):
        before=self.snapshot()
        result=migrate(self.path,True)
        self.assertEqual(self.snapshot(),before)
        self.assertEqual(self.snapshot(result["backup"]),before)
        scope=result["scopes"][0];library=ScopedProductLibrary(self.path)
        products=library.list_scoped_products(scope["dataset_id"],scope["batch_id"])["products"]
        reviews=library.get_scoped_reviews(scope["dataset_id"],products[0]["product_pk"],scope["batch_id"])["reviews"]
        r=reviews[0]
        for key,value in [("review_id","old-id"),("review_text","Raw<br />pump &amp; text"),
                          ("source_row",9),("rating",2),("helpful_vote",7),("timestamp_ms",123)]:
            self.assertEqual(r[key],value)
        self.assertTrue(r["verified_purchase"])

    def test_migration_is_idempotent_and_detects_legacy_drift(self):
        first=migrate(self.path,True)
        second=migrate(self.path,True)
        self.assertEqual(first["scopes"][0]["content_sha256"],second["scopes"][0]["content_sha256"])
        self.assertFalse(second["scopes"][0]["created"])
        with closing(self.old.connect()) as c,c:
            c.execute("UPDATE reviews SET review_text='changed'")
        with self.assertRaises(ScopeConflict):migrate(self.path,True)
        library=ScopedProductLibrary(self.path);scope=first["scopes"][0]
        pk=library.list_scoped_products(scope["dataset_id"],scope["batch_id"])["products"][0]["product_pk"]
        self.assertEqual(library.get_scoped_reviews(scope["dataset_id"],pk,scope["batch_id"])["reviews"][0]["review_text"],"Raw<br />pump &amp; text")

    def test_database_tampering_is_detected_on_repeat(self):
        migrate(self.path,True)
        with closing(self.old.connect()) as c,c:c.execute("UPDATE rw_reviews SET review_text='tampered'")
        with self.assertRaises(ScopeConflict):migrate(self.path,True)

    def test_source_mismatch_rolls_back_schema(self):
        with closing(self.old.connect()) as c,c:c.execute("UPDATE reviews SET source_dataset='different'")
        with self.assertRaises(ValueError):migrate(self.path,True)
        with closing(self.old.connect()) as c:
            self.assertIsNone(c.execute("SELECT name FROM sqlite_master WHERE name='rw_datasets'").fetchone())

    def test_missing_database_is_not_created(self):
        missing=self.path.parent/'missing.sqlite3'
        with self.assertRaises(FileNotFoundError):migrate(missing)
        self.assertFalse(missing.exists())

    def test_late_import_error_rolls_back_migration_ddl(self):
        with patch.object(ScopedProductLibrary,"_import_batch",side_effect=RuntimeError("injected")):
            with self.assertRaises(RuntimeError):migrate(self.path,True)
        with closing(self.old.connect()) as c:
            self.assertIsNone(c.execute("SELECT name FROM sqlite_master WHERE name='rw_datasets'").fetchone())
        self.assertEqual(self.old.counts(),{"products":1,"reviews":1})


if __name__ == "__main__":unittest.main()
