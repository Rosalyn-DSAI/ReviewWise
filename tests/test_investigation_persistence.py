"""Persist real graph results atomically; never create approvals or business tasks."""
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from copy import deepcopy
from pathlib import Path
import tempfile
import unittest
from unittest.mock import Mock, patch

from fastapi import FastAPI
from fastapi.testclient import TestClient

from backend.library.scoped_store import ScopedProductLibrary, stable_id
from backend.library.scoped_api import get_scoped_library
from backend.investigations.api import get_model_provider
from backend.investigations.scoped_api import router as preview_router
from backend.investigations.scoped_workflow import ScopedInvestigationRequest, run_scoped_investigation
from backend.investigations.persistence import InvestigationStore, InvestigationIntegrityError
from backend.investigations.persistence_api import router


class InvestigationPersistenceTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory(); self.addCleanup(temp.cleanup)
        self.path = Path(temp.name)/"library.sqlite3"
        self.library = ScopedProductLibrary(self.path)
        product = {"parent_asin":"PRODUCT-A", "product_title":None, "category":"All_Beauty", "created_at":None}
        self.text = "The pump is easy.<br />Source &amp; unchanged."
        self.reviews = [self.review("R1", self.text, 0, 5), self.review("R2", "The pump broke.", 1, 1)]
        self.library.import_batch("data-a", "batch-a", "source", [product], self.reviews)
        self.library.import_batch("data-b", "batch-b", "source", [product], [self.reviews[0]])
        self.pk = stable_id("P-", "data-a", "PRODUCT-A")
        self.payload = {"dataset_id":"data-a", "product_pk":self.pk, "batch_id":"batch-a", "question":"pump"}
        self.store = InvestigationStore(self.library); self.store.initialize()
        self.app = FastAPI(); self.app.include_router(preview_router); self.app.include_router(router)
        self.app.dependency_overrides[get_scoped_library] = lambda: self.library
        self.provider = Mock(side_effect=AssertionError("Model must not load unless requested"))
        self.app.dependency_overrides[get_model_provider] = lambda: self.provider
        self.client = TestClient(self.app); self.addCleanup(self.client.close)

    def review(self, rid, text, row, rating):
        return {"review_id":rid, "parent_asin":"PRODUCT-A", "asin":"CHILD", "review_title":None,
                "review_text":text, "rating":rating, "helpful_vote":0, "verified_purchase":1,
                "timestamp_ms":10, "source_dataset":"source", "source_row":row}

    def post(self, key="request-001", **changes):
        return self.client.post("/investigations", headers={"Idempotency-Key":key}, json=self.payload | changes)

    def counts(self):
        with closing(self.library.connect()) as c:
            return tuple(c.execute(f"SELECT COUNT(*) FROM {table}").fetchone()[0]
                         for table in ("rw_investigations","rw_investigation_evidence"))

    def test_create_saves_scope_snapshot_and_evidence_links(self):
        response=self.post(); self.assertEqual(response.status_code,201)
        body=response.json(); self.assertTrue(body["persisted"]); self.assertFalse(body["replayed"])
        self.assertTrue(body["investigation_id"].startswith("I-"))
        self.assertEqual(body["record_type"],"saved_evidence_preview")
        self.assertEqual(body["result"]["statistics"]["searched_reviews"],2)
        self.assertEqual(body["result"]["evidence"][0]["review_text"],self.text)
        self.assertEqual(body["result"]["investigation_id"],body["investigation_id"])
        self.assertEqual(self.counts(),(1,2)); self.provider.assert_not_called()

    def test_get_returns_saved_result_without_tools_or_model(self):
        created=self.post().json()
        with patch.object(self.library,"search_scoped_reviews",side_effect=AssertionError("No search")):
            read=self.client.get("/investigations/"+created["investigation_id"])
        self.assertEqual(read.status_code,200)
        self.assertEqual(read.json(),{k:v for k,v in created.items() if k!="replayed"})
        self.provider.assert_not_called()

    def test_snapshot_survives_new_library_instance_and_app(self):
        created=self.post().json()
        new_library=ScopedProductLibrary(self.path)
        record=InvestigationStore(new_library).get(created["investigation_id"])
        self.assertEqual(record["result"],created["result"])
        self.assertEqual(record["created_at"],created["created_at"])

    def test_identical_replay_returns_same_id_without_rerunning_graph(self):
        first=self.post().json()
        with patch("backend.investigations.scoped_workflow.run_scoped_investigation",side_effect=AssertionError("No graph")):
            replay=self.post()
        self.assertEqual(replay.status_code,200)
        self.assertTrue(replay.json()["replayed"])
        self.assertEqual(replay.json()["investigation_id"],first["investigation_id"])
        self.assertEqual(self.counts(),(1,2))

    def test_same_key_different_question_or_options_returns_409(self):
        self.post()
        for changes in [{"question":"battery"},{"limit":1},{"allow_retry":False},{"include_sentiment":True}]:
            with self.subTest(changes=changes): self.assertEqual(self.post(**changes).status_code,409)
        self.assertEqual(self.counts(),(1,2)); self.provider.assert_not_called()

    def test_same_key_different_scope_returns_409(self):
        self.post()
        response=self.post(dataset_id="data-b",batch_id="batch-b",product_pk=stable_id("P-","data-b","PRODUCT-A"))
        self.assertEqual(response.status_code,409); self.assertEqual(self.counts(),(1,2))

    def test_new_key_can_save_another_deliberate_investigation(self):
        a=self.post().json(); b=self.post(key="request-002").json()
        self.assertNotEqual(a["investigation_id"],b["investigation_id"])
        self.assertEqual(self.counts(),(2,4))

    def test_normalized_default_request_is_idempotent(self):
        first=self.post().json()
        replay=self.post(question=" pump ",limit=5,include_sentiment=False,allow_retry=True)
        self.assertEqual(replay.status_code,200)
        self.assertEqual(replay.json()["investigation_id"],first["investigation_id"])

    def test_missing_or_invalid_idempotency_key_returns_422(self):
        self.assertEqual(self.client.post("/investigations",json=self.payload).status_code,422)
        for key in ["", " ", "bad key", "x"*129]:
            self.assertEqual(self.post(key=key).status_code,422)
        self.assertEqual(self.counts(),(0,0))

    def test_invalid_payload_and_wrong_scope_do_not_create_records(self):
        for changes,status in [({"batch_id":"wrong"},404),({"limit":0},422),
                               ({"question":"s"},422),({"approve":True},422)]:
            self.assertEqual(self.post(**changes).status_code,status)
        self.assertEqual(self.counts(),(0,0)); self.provider.assert_not_called()

    def test_no_matches_is_saved_as_insufficient_evidence_without_links(self):
        response=self.post(question="battery",include_sentiment=True)
        self.assertEqual(response.status_code,201)
        body=response.json()
        self.assertEqual(body["status"],"insufficient_evidence")
        self.assertEqual(body["result"]["evidence"],[])
        self.assertEqual(body["result"]["sentiment"]["status"],"not_run_no_evidence")
        self.assertEqual(self.counts(),(1,0)); self.provider.assert_not_called()

    def test_retry_history_and_final_counts_are_saved(self):
        response=self.post(question="pumps")
        self.assertEqual(response.status_code,201)
        result=response.json()["result"]
        self.assertEqual(result["retry_count"],1)
        self.assertEqual(len(result["retrieval_attempts"]),2)
        self.assertEqual(result["statistics"]["searched_reviews"],2)

    def test_sentiment_snapshot_is_not_recomputed_on_read(self):
        model=Mock(); model.predict.return_value={"predicted_label":1,"model_version":"fixture","negative_score":0.2,"positive_score":0.8}
        self.provider.side_effect=None; self.provider.return_value=model
        created=self.post(include_sentiment=True).json()
        self.assertEqual(model.predict.call_count,2)
        for prediction in created["result"]["sentiment"]["review_predictions"]:
            self.assertEqual(prediction["negative_score"], 0.2)
            self.assertEqual(prediction["positive_score"], 0.8)
        read=self.client.get("/investigations/"+created["investigation_id"]).json()
        self.assertEqual(model.predict.call_count,2)
        self.assertEqual(read["result"]["sentiment"],created["result"]["sentiment"])

    def test_model_failure_leaves_no_investigation_or_evidence(self):
        self.provider.side_effect=RuntimeError("offline")
        self.assertEqual(self.post(include_sentiment=True).status_code,503)
        self.assertEqual(self.counts(),(0,0))

    def test_failed_request_does_not_consume_idempotency_key(self):
        self.assertEqual(self.post(batch_id="wrong").status_code,404)
        self.assertEqual(self.post().status_code,201)

    def test_read_unknown_id_returns_404(self):
        self.assertEqual(self.client.get("/investigations/I-unknown").status_code,404)

    def test_preview_remains_nonpersistent(self):
        response=self.client.post("/investigations/scoped-preview",json=self.payload)
        self.assertEqual(response.status_code,200)
        self.assertFalse(response.json()["persisted"])
        self.assertEqual(self.counts(),(0,0))

    def test_late_link_insert_failure_rolls_back_entire_save(self):
        with closing(self.library.connect()) as c,c:
            c.execute("""CREATE TRIGGER fail_second_link BEFORE INSERT ON rw_investigation_evidence
                WHEN NEW.evidence_rank=2 BEGIN SELECT RAISE(ABORT,'injected link failure'); END""")
        self.assertEqual(self.post().status_code,503)
        self.assertEqual(self.counts(),(0,0))
        with closing(self.library.connect()) as c,c:c.execute("DROP TRIGGER fail_second_link")
        self.assertEqual(self.post().status_code,201)

    def test_database_foreign_keys_reject_cross_scope_evidence_link(self):
        body=self.post().json()
        other_pk=stable_id("P-","data-b","PRODUCT-A")
        other=self.library.get_scoped_reviews("data-b",other_pk,"batch-b")["reviews"][0]
        import sqlite3
        with closing(self.library.connect()) as c,c:
            with self.assertRaises(sqlite3.IntegrityError):
                c.execute("""INSERT INTO rw_investigation_evidence VALUES (?,?,?,?,?,?)""",
                          (body["investigation_id"],3,other["review_pk"],"data-a",self.pk,"batch-a"))

    def test_corrupted_saved_snapshot_returns_503(self):
        body=self.post().json()
        with closing(self.library.connect()) as c,c:
            c.execute("UPDATE rw_investigations SET result_json='{}'")
        self.assertEqual(self.client.get("/investigations/"+body["investigation_id"]).status_code,503)

    def test_missing_saved_evidence_link_is_detected(self):
        body=self.post().json()
        with closing(self.library.connect()) as c,c:c.execute("DELETE FROM rw_investigation_evidence WHERE evidence_rank=2")
        self.assertEqual(self.client.get("/investigations/"+body["investigation_id"]).status_code,503)

    def test_changed_source_batch_rejected_before_save(self):
        with closing(self.library.connect()) as c,c:
            c.execute("UPDATE rw_reviews SET review_text='changed pump' WHERE batch_id='batch-a'")
        self.assertEqual(self.post().status_code,409)
        self.assertEqual(self.counts(),(0,0))

    def test_saved_snapshot_remains_historical_after_manual_source_edit(self):
        created=self.post().json()
        with closing(self.library.connect()) as c,c:c.execute("UPDATE rw_reviews SET review_text='changed' WHERE batch_id='batch-a'")
        read=self.client.get("/investigations/"+created["investigation_id"]).json()
        self.assertEqual(read["result"]["evidence"][0]["review_text"],self.text)

    def test_forged_evidence_and_statistics_are_rejected(self):
        request=ScopedInvestigationRequest(**self.payload)
        original=run_scoped_investigation(self.library,request)
        mutations=[lambda r:r["evidence"][0].update(review_text="fabricated"),
                   lambda r:r["statistics"].update(matched_reviews=999),
                   lambda r:r["evidence"][0].update(batch_id="batch-b"),
                   lambda r:r["retrieval_attempts"][0].update(query="battery")]
        for mutate in mutations:
            result=deepcopy(original);mutate(result)
            with self.assertRaises(InvestigationIntegrityError):self.store.save("forged",request,result)
            self.assertEqual(self.counts(),(0,0))

    def test_two_concurrent_saves_share_one_record(self):
        request=ScopedInvestigationRequest(**self.payload)
        result=run_scoped_investigation(self.library,request)
        def save(_):return InvestigationStore(self.library).save("concurrent",request,result)
        with ThreadPoolExecutor(max_workers=2) as executor:outcomes=list(executor.map(save,range(2)))
        self.assertEqual(len({record["investigation_id"] for record,_ in outcomes}),1)
        self.assertEqual(sorted(created for _,created in outcomes),[False,True])
        self.assertEqual(self.counts(),(1,2))

    def test_no_task_tables_or_model_training_are_created(self):
        self.post()
        with closing(self.library.connect()) as c:
            names={r[0] for r in c.execute("SELECT name FROM sqlite_master WHERE type='table'")}
        self.assertFalse(names.intersection({"tasks","task_history","rw_tasks","suggestions"}))
        self.provider.assert_not_called()


if __name__ == "__main__":unittest.main()
