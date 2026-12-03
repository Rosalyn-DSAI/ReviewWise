"""Local LangGraph and HTTP tests using temporary SQLite, without LLM calls."""
from contextlib import closing
from pathlib import Path
import tempfile
import unittest
from unittest.mock import Mock, patch

from fastapi import FastAPI
from fastapi.testclient import TestClient
from pydantic import ValidationError

from backend.library.api import get_product_library
from backend.library.store import ProductLibrary
from backend.investigations.api import get_model_provider, router
from backend.investigations.workflow import InvestigationRequest, run_investigation


# Use temporary SQLite and real local LangGraph without loading or training sentiment models.
class InvestigationTests(unittest.TestCase):
    def setUp(self):
        self.tempdir = tempfile.TemporaryDirectory()
        self.addCleanup(self.tempdir.cleanup)
        self.library = ProductLibrary(Path(self.tempdir.name) / "test.sqlite3")
        self.library.initialize()
        self.text = "I like the pump.<br />Convenient &amp; easy."
        with closing(self.library.connect()) as connection, connection:
            connection.executemany(
                "INSERT INTO products(parent_asin,category,source_dataset) VALUES (?,?,?)",
                [("PARENT-A", "All_Beauty", "source-a"),
                 ("PARENT-B", "All_Beauty", "source-a")],
            )
            connection.executemany(
                """INSERT INTO reviews(review_id,parent_asin,review_text,rating,
                                       source_dataset,source_row) VALUES (?,?,?,?,?,?)""",
                [("R1", "PARENT-A", self.text, 5, "source-a", 0),
                 ("R2", "PARENT-A", "The pump broke.", 1, "source-a", 1),
                 ("R3", "PARENT-B", "pump", 1, "source-a", 2),
                 ("R4", "PARENT-A", "pump", 1, "source-b", 0)],
            )
        self.payload = {"parent_asin": "PARENT-A", "source_dataset": "source-a",
                        "question": "What do customers say about the pump?", "limit": 5}
        self.app = FastAPI()
        self.app.include_router(router)
        self.app.dependency_overrides[get_product_library] = lambda: self.library
        self.addCleanup(self.app.dependency_overrides.clear)
        self.client = TestClient(self.app)
        self.addCleanup(self.client.close)

    def post(self, **changes):
        return self.client.post("/investigations/preview", json=self.payload | changes)

    def test_match_branch_keeps_both_customer_experiences(self):
        response = self.post()
        self.assertEqual(response.status_code, 200)
        body = response.json()
        self.assertEqual(body["status"], "keyword_evidence_found")
        self.assertEqual(body["trace"], ["validate_scope", "retrieve_reviews",
                                          "prepare_evidence_preview"])
        self.assertEqual({e["review_id"] for e in body["evidence"]}, {"R1", "R2"})

    def test_empty_branch_reports_insufficiency(self):
        body = self.post(question="battery").json()
        self.assertEqual(body["status"], "insufficient_evidence")
        self.assertEqual(body["evidence"], [])
        self.assertEqual(body["trace"][-1], "report_insufficient_evidence")
        self.assertIn("does not prove", body["summary"])

    def test_scope_and_verbatim_citations(self):
        body = self.post().json()
        self.assertTrue(body["evidence"])
        for item in body["evidence"]:
            self.assertEqual(item["parent_asin"], "PARENT-A")
            self.assertEqual(item["source_dataset"], "source-a")
        item = next(e for e in body["evidence"] if e["review_id"] == "R1")
        self.assertEqual(item["review_text"], self.text)
        self.assertEqual(item["source_row"], 0)

    def test_counts_distinguish_population_matches_and_returned(self):
        body = self.post(limit=1).json()
        self.assertEqual(body["statistics"]["searched_reviews"], 2)
        self.assertEqual(body["statistics"]["matched_reviews"], 2)
        self.assertEqual(body["statistics"]["returned_reviews"], 1)
        self.assertEqual(len(body["evidence"]), 1)

    def test_wrong_product_or_source_returns_404(self):
        for change in ({"parent_asin": "UNKNOWN"}, {"source_dataset": "wrong"}):
            with self.subTest(change=change):
                self.assertEqual(self.post(**change).status_code, 404)

    def test_invalid_questions_return_422(self):
        for question in ("", "   ", "123 !!!", "what do customers say", "x" * 501):
            with self.subTest(question=question):
                self.assertEqual(self.post(question=question).status_code, 422)

    def test_invalid_parameters_return_422(self):
        for change in ({"limit": 0}, {"limit": 21}, {"limit": True},
                       {"source_dataset": " "}, {"parent_asin": "A"},
                       {"question": 123}, {"approve": True}):
            with self.subTest(change=change):
                self.assertEqual(self.post(**change).status_code, 422)
        self.assertEqual(self.client.post("/investigations/preview", json={}).status_code, 422)

    def test_preview_is_explicitly_non_llm_and_nonpersistent(self):
        before = self.library.database_path.read_bytes()
        body = self.post().json()
        self.assertFalse(body["llm_used"])
        self.assertFalse(body["persisted"])
        self.assertEqual(body["report_type"], "deterministic_template")
        self.assertNotIn("task_id", body)
        self.assertEqual(self.library.database_path.read_bytes(), before)

    def test_repeated_calls_do_not_share_state(self):
        first = self.post().json()
        empty = self.post(question="battery").json()
        self.assertEqual(empty["evidence"], [])
        self.assertEqual(first, self.post().json())

    def test_direct_graph_call_uses_same_validation(self):
        result = run_investigation(self.library, InvestigationRequest(**self.payload))
        self.assertEqual(result, self.post().json())
        with self.assertRaises(ValidationError):
            InvestigationRequest(**(self.payload | {"question": " "}))

    def test_out_of_scope_evidence_stops_graph(self):
        bad = self.library.search_reviews(**self.payload)
        bad["evidence"][0]["parent_asin"] = "PARENT-B"
        with patch.object(self.library, "search_reviews", return_value=bad):
            with self.assertRaisesRegex(RuntimeError, "outside"):
                run_investigation(self.library, InvestigationRequest(**self.payload))

    def test_duplicate_evidence_stops_graph(self):
        bad = self.library.search_reviews(**self.payload)
        bad["evidence"].append(dict(bad["evidence"][0]))
        with patch.object(self.library, "search_reviews", return_value=bad):
            with self.assertRaisesRegex(RuntimeError, "duplicate"):
                run_investigation(self.library, InvestigationRequest(**self.payload))


    def test_retry_recovers_plural_query(self):
        body = self.post(question="pumps").json()
        self.assertEqual(body["status"], "keyword_evidence_found")
        self.assertEqual(body["retry_count"], 1)
        self.assertEqual(len(body["retrieval_attempts"]), 2)
        self.assertEqual(body["retrieval_attempts"][0]["matched_reviews"], 0)
        self.assertEqual(body["retrieval_attempts"][1]["matched_reviews"], 2)
        self.assertEqual(body["question"], "pumps")
        self.assertEqual(body["statistics"]["searched_reviews"], 2)
        self.assertIn("retry_retrieval", body["trace"])

    def test_retry_disabled_returns_no_matches(self):
        body = self.post(question="pumps", allow_retry=False).json()
        self.assertEqual(body["status"], "insufficient_evidence")
        self.assertEqual(body["retry_count"], 0)
        self.assertEqual(len(body["retrieval_attempts"]), 1)

    def test_no_variant_does_not_repeat_identical_search(self):
        body = self.post(question="battery").json()
        self.assertEqual(body["retry_count"], 0)
        self.assertEqual(len(body["retrieval_attempts"]), 1)

    def test_unproductive_retry_stops_after_two_calls(self):
        with patch.object(self.library, "search_reviews", wraps=self.library.search_reviews) as search:
            body = self.post(question="boxes").json()
        self.assertEqual(search.call_count, 2)
        self.assertEqual(body["status"], "insufficient_evidence")
        self.assertEqual(body["retry_count"], 1)
        self.assertEqual(body["trace"][-1], "report_insufficient_evidence")

    def test_initial_matches_skip_retry(self):
        with patch.object(self.library, "search_reviews", wraps=self.library.search_reviews) as search:
            body = self.post().json()
        self.assertEqual(search.call_count, 1)
        self.assertEqual(body["retry_count"], 0)

    def fake_model(self):
        model = Mock()
        model.predict.side_effect = lambda text: {
            "predicted_label": 0 if "broke" in text else 1,
            "model_version": "test-model-v1",
            "negative_score": 0.8 if "broke" in text else 0.2,
            "positive_score": 0.2 if "broke" in text else 0.8,
        }
        return model

    def test_sentiment_is_lazy_when_not_requested(self):
        provider = Mock(side_effect=AssertionError("Model must not load"))
        self.app.dependency_overrides[get_model_provider] = lambda: provider
        self.assertEqual(self.post().status_code, 200)
        provider.assert_not_called()

    def test_requested_sentiment_counts_and_ids(self):
        model = self.fake_model()
        provider = Mock(return_value=model)
        self.app.dependency_overrides[get_model_provider] = lambda: provider
        body = self.post(include_sentiment=True).json()
        sentiment = body["sentiment"]
        self.assertEqual(sentiment["scope"], "returned_evidence_only")
        self.assertEqual(sentiment["predicted_positive"], 1)
        self.assertEqual(sentiment["predicted_negative"], 1)
        self.assertEqual(sentiment["count_denominator"], 2)
        self.assertEqual(sentiment["model_version"], "test-model-v1")
        self.assertEqual({p["review_id"] for p in sentiment["review_predictions"]}, {"R1", "R2"})
        provider.assert_called_once()
        self.assertEqual(model.predict.call_count, 2)
        self.assertIn("classify_evidence", body["trace"])

    def test_sentiment_limit_defines_its_denominator(self):
        model = self.fake_model()
        self.app.dependency_overrides[get_model_provider] = lambda: lambda: model
        body = self.post(include_sentiment=True, limit=1).json()
        self.assertEqual(body["statistics"]["matched_reviews"], 2)
        self.assertEqual(body["sentiment"]["count_denominator"], 1)
        self.assertEqual(model.predict.call_count, 1)

    def test_no_evidence_does_not_load_requested_model(self):
        provider = Mock(side_effect=AssertionError("Model must not load"))
        self.app.dependency_overrides[get_model_provider] = lambda: provider
        body = self.post(question="battery", include_sentiment=True).json()
        self.assertEqual(body["sentiment"]["status"], "not_run_no_evidence")
        provider.assert_not_called()

    def test_unavailable_model_returns_503(self):
        provider = Mock(side_effect=RuntimeError("Private artifact path"))
        self.app.dependency_overrides[get_model_provider] = lambda: provider
        response = self.post(include_sentiment=True)
        self.assertEqual(response.status_code, 503)
        self.assertNotIn("Private artifact path", response.text)

    def test_rejected_text_is_reported_as_skipped(self):
        model = self.fake_model()
        model.predict.side_effect = [ValueError("Invalid text"),
                                    {"predicted_label": 0, "model_version": "test-model-v1", "negative_score": 0.8, "positive_score": 0.2}]
        self.app.dependency_overrides[get_model_provider] = lambda: lambda: model
        sentiment = self.post(include_sentiment=True).json()["sentiment"]
        self.assertEqual(sentiment["skipped_review_ids"], ["R1"])
        self.assertEqual(sentiment["processed_reviews"], 1)
        self.assertEqual(sentiment["count_denominator"], 1)

    def test_all_rejected_text_has_zero_denominator(self):
        model = Mock()
        model.predict.side_effect = ValueError("Invalid text")
        self.app.dependency_overrides[get_model_provider] = lambda: lambda: model
        sentiment = self.post(include_sentiment=True).json()["sentiment"]
        self.assertEqual(sentiment["status"], "no_eligible_reviews")
        self.assertEqual(sentiment["count_denominator"], 0)
        self.assertIsNone(sentiment["model_version"])

    def test_retry_then_sentiment_remains_read_only_and_scoped(self):
        model = self.fake_model()
        self.app.dependency_overrides[get_model_provider] = lambda: lambda: model
        before = self.library.database_path.read_bytes()
        body = self.post(question="pumps", include_sentiment=True).json()
        self.assertEqual(body["retry_count"], 1)
        self.assertEqual({e["review_id"] for e in body["evidence"]}, {"R1", "R2"})
        self.assertEqual(body["sentiment"]["processed_reviews"], 2)
        self.assertEqual(self.library.database_path.read_bytes(), before)

    def test_new_flags_require_boolean_values(self):
        for changes in ({"include_sentiment": "yes"}, {"allow_retry": 1}):
            with self.subTest(changes=changes):
                self.assertEqual(self.post(**changes).status_code, 422)



    def scored_response(self, changes=None):
        prediction = {"predicted_label": 1, "model_version": "score-fixture-v1",
                      "negative_score": 0.1234, "positive_score": 0.8766}
        prediction.update(changes or {})
        model = Mock()
        model.predict.return_value = prediction
        self.app.dependency_overrides[get_model_provider] = lambda: lambda: model
        return self.post(include_sentiment=True)

    def test_class_scores_and_per_review_model_version_are_preserved(self):
        response = self.scored_response()
        self.assertEqual(response.status_code, 200)
        sentiment = response.json()["sentiment"]
        self.assertEqual(sentiment["score_basis"], "uncalibrated_softmax_class_scores")
        self.assertIs(sentiment["scores_calibrated"], False)
        for prediction in sentiment["review_predictions"]:
            self.assertEqual(prediction["negative_score"], 0.1234)
            self.assertEqual(prediction["positive_score"], 0.8766)
            self.assertEqual(prediction["model_version"], "score-fixture-v1")

    def test_nonfinite_class_scores_return_503(self):
        for value in (float("nan"), float("inf"), float("-inf")):
            with self.subTest(value=value):
                self.assertEqual(self.scored_response({"positive_score": value}).status_code, 503)

    def test_out_of_range_class_scores_return_503(self):
        for value in (-0.1, 1.1):
            with self.subTest(value=value):
                self.assertEqual(self.scored_response({"positive_score": value}).status_code, 503)

    def test_boolean_and_string_class_scores_return_503(self):
        for value in (True, "0.8766", None):
            with self.subTest(value=value):
                self.assertEqual(self.scored_response({"positive_score": value}).status_code, 503)

    def test_missing_class_scores_return_503(self):
        model = Mock()
        model.predict.return_value = {"predicted_label": 1, "model_version": "fixture"}
        self.app.dependency_overrides[get_model_provider] = lambda: lambda: model
        self.assertEqual(self.post(include_sentiment=True).status_code, 503)

    def test_class_scores_must_sum_to_one(self):
        self.assertEqual(self.scored_response({"negative_score": 0.7}).status_code, 503)

    def test_label_must_agree_with_class_score_order(self):
        self.assertEqual(self.scored_response({"predicted_label": 0}).status_code, 503)

    def test_rounded_score_tie_is_allowed(self):
        self.assertEqual(self.scored_response({"negative_score": 0.5, "positive_score": 0.5}).status_code, 200)


if __name__ == "__main__":
    unittest.main()
