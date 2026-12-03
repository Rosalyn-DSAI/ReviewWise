"""Smoke-test the REAL provisional ReviewWise model bundle.

Run from the repository root using the intended Python environment:
    python -m scripts.smoke_inference

This script does not retrain or modify the model.
"""

from __future__ import annotations

from backend.ml.sentiment_service import SentimentService
from scripts.model_artifacts import verify_manifest

EXAMPLES = (
    ("I love this product. It works really well!", "positive"),
    ("Terrible quality. It broke after one day.", "negative"),
)


def main() -> None:
    # Verify hashes before loading joblib/PyTorch artifacts. Only use trusted files.
    verify_manifest()
    service = SentimentService()
    for review, expected in EXAMPLES:
        prediction = service.predict(review)
        assert prediction["sentiment"] == expected, (
            f"Expected {expected!r}; got {prediction['sentiment']!r}. "
            "If the model was updated, review the expected regression cases."
        )
        assert prediction["predicted_label"] == (expected == "positive")
        assert prediction["model_version"] == "provisional-mlp-chi2-5000"
        assert abs(prediction["negative_score"] + prediction["positive_score"] - 1) <= 0.0002
        print(f"PASS [{expected}]: {review}")
    print("PASS: real-artifact smoke test completed; no model training was run.")


if __name__ == "__main__":
    main()
