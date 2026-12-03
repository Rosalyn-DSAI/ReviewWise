"""Evaluate the saved sentiment model on the original product-group test split."""

import argparse
import csv
import json
import platform
from collections import Counter
from pathlib import Path
from tempfile import TemporaryDirectory

import torch
from sklearn.metrics import accuracy_score, classification_report, confusion_matrix

from backend.ml.sentiment_service import SentimentService
from scripts.model_artifacts import package_versions, sha256_file, verify_manifest


ROOT = Path(__file__).resolve().parents[1]
DATA = ROOT / "data" / "processed"
CANDIDATES = DATA / "all_beauty_sentiment_candidates.csv"
MANIFEST = DATA / "all_beauty_split_manifest_provisional.csv"
EXPECTED_COUNTS = {"test": {0: 241, 1: 732}, "validation": {0: 203, 1: 729}}
CLASS_NAMES = ["negative", "positive"]


def read_records(path, fields):
    with path.open(encoding="utf-8-sig", newline="") as source:
        reader = csv.DictReader(source)
        if not fields.issubset(reader.fieldnames or []):
            raise ValueError(f"Missing expected columns in {path.name}.")
        records = {}
        for row in reader:
            sample_row = int(row["sample_row"])
            if sample_row < 0 or sample_row in records:
                raise ValueError(f"Invalid or duplicate sample_row {sample_row} in {path.name}.")
            records[sample_row] = row
    return records


def load_split(selected_split):
    identity = {"sample_row", "parent_asin", "sentiment_label"}
    candidates = read_records(CANDIDATES, identity | {"review_text_clean"})
    assignments = read_records(MANIFEST, identity | {"split"})
    if candidates.keys() != assignments.keys():
        raise ValueError("The candidate and split files contain different sample IDs.")

    product_splits = {}
    selected = []
    for sample_row, assignment in sorted(assignments.items()):
        candidate = candidates[sample_row]
        product, split = assignment["parent_asin"], assignment["split"]
        if not product or split not in {"train", "validation", "test"}:
            raise ValueError(f"Invalid product or split for sample_row {sample_row}.")
        if product_splits.setdefault(product, split) != split:
            raise ValueError(f"Product {product} appears in multiple splits.")
        if any(candidate[field] != assignment[field] for field in ("parent_asin", "sentiment_label")):
            raise ValueError(f"Candidate and split files disagree for sample_row {sample_row}.")
        if split == selected_split:
            selected.append(candidate)

    if Counter(int(row["sentiment_label"]) for row in selected) != EXPECTED_COUNTS[selected_split]:
        raise ValueError(f"Class counts differ from the recorded {selected_split} split.")
    if any(not (row["review_text_clean"] or "").strip() for row in selected):
        raise ValueError(f"The {selected_split} split contains a missing review body.")
    return selected


def evaluate(rows, split):
    verify_manifest()
    service = SentimentService()
    # The stored review_text_clean column is the same input used for training.
    text = [row["review_text_clean"] for row in rows]
    features = service.selector.transform(service.vectorizer.transform(text))
    predictions = []
    with torch.inference_mode():
        for start in range(0, len(rows), 128):
            batch = torch.as_tensor(features[start:start + 128].toarray(), dtype=torch.float32)
            predictions.extend(service.model(batch).argmax(dim=1).tolist())

    labels = [int(row["sentiment_label"]) for row in rows]
    report = classification_report(
        labels, predictions, labels=[0, 1], target_names=CLASS_NAMES, output_dict=True, zero_division=0,
    )
    metrics = {
        "model": "provisional-mlp-chi2-5000",
        "split": split,
        "language_filter": "none",
        "reviews": len(rows),
        "products": len({row["parent_asin"] for row in rows}),
        "label_mapping": {"negative": "1–2 stars", "positive": "4–5 stars"},
        "accuracy": accuracy_score(labels, predictions),
        "macro_f1": report["macro avg"]["f1-score"],
        "per_class": {name: report[name] for name in CLASS_NAMES},
        "confusion_matrix_label_order": CLASS_NAMES,
        "confusion_matrix": confusion_matrix(labels, predictions, labels=[0, 1]).tolist(),
        "input_sha256": {path.name: sha256_file(path) for path in (CANDIDATES, MANIFEST)},
        "python_version": platform.python_version(),
        "package_versions": package_versions(),
    }
    return metrics, predictions


def save_results(output, metrics, rows, predictions):
    # Stage complete results before publishing the output directory.
    output.parent.mkdir(parents=True, exist_ok=True)
    with TemporaryDirectory(dir=output.parent) as temp_dir:
        staged = Path(temp_dir) / "results"
        staged.mkdir()
        (staged / "metrics.json").write_text(json.dumps(metrics, indent=2) + "\n", encoding="utf-8")
        with (staged / "predictions.csv").open("w", encoding="utf-8-sig", newline="") as destination:
            writer = csv.writer(destination)
            writer.writerow(["sample_row", "parent_asin", "true_label", "predicted_label"])
            for row, prediction in zip(rows, predictions, strict=True):
                writer.writerow([row["sample_row"], row["parent_asin"], row["sentiment_label"], prediction])
        if output.exists():
            raise FileExistsError(f"Results already exist at {output}.")
        staged.rename(output)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--validation-check", action="store_true", help="Check the 932 validation rows without writing results.")
    args = parser.parse_args()
    split = "validation" if args.validation_check else "test"
    output = ROOT / "evaluation" / "sentiment_heldout"
    if split == "test" and output.exists():
        parser.exit(1, f"Results already exist at {output}.\n")

    rows = load_split(split)
    metrics, predictions = evaluate(rows, split)
    if split == "test":
        save_results(output, metrics, rows, predictions)
    print(json.dumps(metrics, indent=2))
    if split == "test":
        print(f"Saved results to {output}")


if __name__ == "__main__":
    main()
