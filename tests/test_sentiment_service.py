"""Isolated tests for the EXISTING ReviewWise SentimentService.

Creates tiny synthetic test artifacts in a temporary folder, so the tests can
run even when the private/provisional trained artifacts have not been shared.
These tests check the service interface, NOT real-world model accuracy.
"""

import tempfile
from pathlib import Path
import unittest
from unittest.mock import patch

import joblib
import numpy as np
import torch
from torch import nn
from sklearn.feature_extraction.text import TfidfVectorizer
from sklearn.feature_selection import SelectKBest, chi2

from backend.ml import sentiment_service as service_module


class SentimentServiceTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.temporary_directory = tempfile.TemporaryDirectory()
        artifact_directory = Path(cls.temporary_directory.name)

        # Synthetic features verify the loading and prediction pipeline without
        # depending on the student's real model checkpoints.
        examples = [
            "excellent quality love", "wonderful product works",
            "terrible broken bad", "awful poor quality",
            "good and lovely", "damaged and defective",
        ]
        labels = np.array([1, 1, 0, 0, 1, 0])
        vectorizer = TfidfVectorizer(ngram_range=(1, 2))
        features = vectorizer.fit_transform(examples)
        feature_count = min(5, features.shape[1])
        selector = SelectKBest(chi2, k=feature_count).fit(features, labels)
        joblib.dump(vectorizer, artifact_directory / "tfidf_vectorizer.joblib")
        joblib.dump(selector, artifact_directory / "chi2_5000.joblib")

        torch.manual_seed(7)
        model = nn.Sequential(
            nn.Linear(feature_count, 64), nn.ReLU(), nn.Dropout(0.3),
            nn.Linear(64, 2),
        )
        torch.save({
            "model_state_dict": model.state_dict(),
            "input_features": feature_count,
            "hidden_size": 64,
            "dropout": 0.3,
            "class_labels": [0, 1],
        }, artifact_directory / "mlp_chi2_5000.pt")

        with patch.object(service_module, "MODEL_DIRECTORY", artifact_directory):
            cls.service = service_module.SentimentService()

    @classmethod
    def tearDownClass(cls):
        cls.temporary_directory.cleanup()

    def test_html_and_whitespace_preprocessing(self):
        cleaned = self.service.preprocess("  Not<br/>good &amp; damaged  ")
        self.assertEqual(cleaned, "Not good & damaged")

    def test_output_schema_and_scores(self):
        result = self.service.predict("Wonderful product works well")
        self.assertEqual(
            set(result),
            {"sentiment", "predicted_label", "negative_score",
             "positive_score", "model_version"},
        )
        self.assertIn(result["sentiment"], {"positive", "negative"})
        self.assertIn(result["predicted_label"], {0, 1})
        self.assertEqual(result["sentiment"],
                         "positive" if result["predicted_label"] else "negative")
        self.assertGreaterEqual(result["positive_score"], 0.0)
        self.assertLessEqual(result["positive_score"], 1.0)
        self.assertAlmostEqual(
            result["negative_score"] + result["positive_score"], 1, places=3
        )

    def test_prediction_is_repeatable(self):
        review = "Very good quality but shipping was slow"
        self.assertEqual(self.service.predict(review), self.service.predict(review))

    def test_invalid_reviews_are_rejected(self):
        for invalid in ("", "   ", "12345 !!!", 12345, None):
            with self.subTest(invalid=invalid):
                with self.assertRaises(ValueError):
                    self.service.predict(invalid)


if __name__ == "__main__":
    unittest.main()
