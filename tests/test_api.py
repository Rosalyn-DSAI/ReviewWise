"""Isolated HTTP tests; the real-model smoke test is separate.

Run from the project root: python -m unittest discover -s tests -v
"""

import unittest

from fastapi.testclient import TestClient
from backend.main import app, get_sentiment_service


class StubSentimentService:
    """Test the API contract without requiring local model files."""

    def predict(self, review_text: str) -> dict:
        if not any(character.isalpha() for character in review_text):
            raise ValueError("Review text must contain alphabetic content.")
        positive = "love" in review_text.lower()
        return {
            "sentiment": "positive" if positive else "negative",
            "predicted_label": int(positive),
            "negative_score": 0.1 if positive else 0.9,
            "positive_score": 0.9 if positive else 0.1,
            "model_version": "test-stub",
        }


class ReviewWiseAPITests(unittest.TestCase):
    def setUp(self):
        app.dependency_overrides[get_sentiment_service] = lambda: StubSentimentService()
        self.client = TestClient(app)

    def tearDown(self):
        self.client.close()
        app.dependency_overrides.clear()

    def test_health_reports_ready(self):
        response = self.client.get("/health")
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json()["status"], "ready")

    def test_positive_prediction_contract(self):
        response = self.client.post("/predict", json={"review_text": "I love this"})
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json()["predicted_label"], 1)
        self.assertEqual(response.json()["model_version"], "test-stub")

    def test_rejects_empty_input(self):
        response = self.client.post("/predict", json={"review_text": ""})
        self.assertEqual(response.status_code, 422)

    def test_rejects_non_alphabetic_input(self):
        response = self.client.post("/predict", json={"review_text": "1234 !!!"})
        self.assertEqual(response.status_code, 422)

    def test_rejects_oversized_input(self):
        response = self.client.post("/predict", json={"review_text": "a" * 10_001})
        self.assertEqual(response.status_code, 422)


if __name__ == "__main__":
    unittest.main()
