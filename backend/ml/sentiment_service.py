"""
ReviewWise Sentiment Inference Service.

Loads the trained TF-IDF, chi-square selector, and MLP artifacts
to classify new customer reviews without retraining the model.
"""

from pathlib import Path
import html
import re

import joblib
import torch
from torch import nn


# Resolve artifact paths relative to the ReviewWise project.
PROJECT_ROOT = Path(__file__).resolve().parents[2]
MODEL_DIRECTORY = PROJECT_ROOT / "models" / "provisional"


class SentimentService:
    """Run sentiment predictions using the saved ReviewWise MLP."""

    def __init__(self):
        # Load the same fitted transformations used during training.
        self.vectorizer = joblib.load(
            MODEL_DIRECTORY / "tfidf_vectorizer.joblib"
        )

        self.selector = joblib.load(
            MODEL_DIRECTORY / "chi2_5000.joblib"
        )

        checkpoint = torch.load(
            MODEL_DIRECTORY / "mlp_chi2_5000.pt",
            map_location="cpu",
            weights_only=True
        )

        # Reconstruct the original trained MLP architecture.
        self.model = nn.Sequential(
            nn.Linear(checkpoint["input_features"],
                      checkpoint["hidden_size"]),
            nn.ReLU(),
            nn.Dropout(checkpoint["dropout"]),
            nn.Linear(checkpoint["hidden_size"], 2)
        )

        self.model.load_state_dict(checkpoint["model_state_dict"])
        self.model.eval()

    @staticmethod
    def preprocess(text):
        """Apply the same text normalization used during training."""
        text = html.unescape(text)
        text = re.sub(r"<br\s*/?>", " ", text, flags=re.IGNORECASE)
        return " ".join(text.split())

    def predict(self, review_text):
        """Return the predicted sentiment and uncalibrated class scores."""

        if not isinstance(review_text, str) or not review_text.strip():
            raise ValueError("Review text must be a nonempty string.")

        cleaned_text = self.preprocess(review_text)

        if not re.search(r"[^\W\d_]", cleaned_text):
            raise ValueError("Review text must contain alphabetic content.")

        # Apply the saved feature transformations in training order.
        features = self.vectorizer.transform([cleaned_text])
        selected_features = self.selector.transform(features)

        inputs = torch.tensor(
            selected_features.toarray(),
            dtype=torch.float32
        )

        # Inference does not update the neural-network weights.
        with torch.inference_mode():
            logits = self.model(inputs)
            probabilities = torch.softmax(logits, dim=1)[0]

        predicted_label = int(probabilities.argmax().item())

        return {
            "sentiment": "positive" if predicted_label == 1 else "negative",
            "predicted_label": predicted_label,
            "negative_score": round(float(probabilities[0]), 4),
            "positive_score": round(float(probabilities[1]), 4),
            "model_version": "provisional-mlp-chi2-5000"
        }


# Execute simple inference checks when this script is run directly.
if __name__ == "__main__":
    sentiment_service = SentimentService()

    sample_reviews = [
        "I love this product. It works really well!",
        "Terrible quality. It broke after one day."
    ]

    for review in sample_reviews:
        print("\nReview:", review)
        print("Prediction:", sentiment_service.predict(review))