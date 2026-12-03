"""Export a reproducible sample of the saved held-out sentiment errors."""

import argparse
import csv
import random
from collections import Counter
from pathlib import Path

from scripts.evaluate_sentiment_test import ROOT, load_split, read_records


EVALUATION = ROOT / "evaluation" / "sentiment_heldout"
SAMPLE_SIZE = 10
SEED = 42
DIRECTIONS = {(0, 1): "negative_to_positive", (1, 0): "positive_to_negative"}


def export_errors(predictions_path, output):
    fields = {"sample_row", "parent_asin", "true_label", "predicted_label"}
    predictions = read_records(predictions_path, fields)
    test_rows = {int(row["sample_row"]): row for row in load_split("test")}
    if predictions.keys() != test_rows.keys():
        raise ValueError("Saved predictions must cover exactly the original test split.")

    errors = {direction: [] for direction in DIRECTIONS.values()}
    confusion = Counter()
    for sample_row, prediction in sorted(predictions.items()):
        review = test_rows[sample_row]
        true = int(prediction["true_label"])
        predicted = int(prediction["predicted_label"])
        if true != int(review["sentiment_label"]) or prediction["parent_asin"] != review["parent_asin"]:
            raise ValueError(f"Prediction identity or label differs for sample_row {sample_row}.")
        if predicted not in (0, 1):
            raise ValueError(f"Invalid predicted_label for sample_row {sample_row}.")
        confusion[true, predicted] += 1
        if true != predicted:
            body = review["review_text_clean"]
            # Escape formula-like text for safe viewing in spreadsheet apps.
            if body.lstrip().startswith(("=", "+", "-", "@", "＝", "＋", "－", "＠")):
                body = "'" + body
            errors[DIRECTIONS[true, predicted]].append(
                (sample_row, review["parent_asin"], DIRECTIONS[true, predicted], true, predicted, body)
            )

    rng = random.Random(SEED)
    with output.open("x", encoding="utf-8-sig", newline="") as destination:
        writer = csv.writer(destination, quoting=csv.QUOTE_ALL)
        writer.writerow(("sample_row", "parent_asin", "direction", "true_label", "predicted_label",
                         "review_text_clean", "error_category", "reviewer_note"))
        for direction, rows in errors.items():
            sample = rng.sample(rows, min(SAMPLE_SIZE, len(rows)))
            writer.writerows((*row, "", "") for row in sorted(sample))
            print(f"{direction}: sampled {len(sample)} of {len(rows)} errors")

    print(f"Confusion matrix: {[[confusion[t, p] for p in (0, 1)] for t in (0, 1)]}")
    print(f"Saved review sheet to {output.resolve()}")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--predictions", type=Path, default=EVALUATION / "predictions.csv")
    parser.add_argument("--output", type=Path, default=EVALUATION / "error_review_sample.csv")
    args = parser.parse_args()
    try:
        export_errors(args.predictions, args.output)
    except (OSError, ValueError, TypeError, csv.Error) as error:
        parser.exit(1, f"Export failed: {error}\n")


if __name__ == "__main__":
    main()
