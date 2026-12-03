"""Read-only product sentiment over one immutable SQLite read snapshot."""
from contextlib import closing
from datetime import datetime, timezone
from time import perf_counter


def analyze_product(library, service, dataset_id, product_pk, batch_id):
    started = perf_counter()
    # One connection provides a consistent snapshot; never writes predictions or reviews.
    with closing(library.connect()) as connection:
        connection.execute("BEGIN")
        product = library._product(connection, dataset_id, product_pk, batch_id)
        rows = [dict(row) for row in library._reviews(
            connection, dataset_id, product_pk, batch_id)]
    counts = {"positive": 0, "negative": 0}
    predictions = []
    versions = set()
    for row in rows:
        item = row | {"verified_purchase": bool(row["verified_purchase"])}
        try:
            prediction = service.predict(row["review_text"])
        except ValueError:
            item.update(predicted_sentiment=None, prediction_error="No usable alphabetic text.")
        else:
            label = prediction["sentiment"]
            if label not in counts:
                raise RuntimeError("Unexpected model label")
            counts[label] += 1
            versions.add(prediction["model_version"])
            item.update(prediction, predicted_sentiment=label, prediction_error=None)
        predictions.append(item)
    analyzed = sum(counts.values())
    return {
        "dataset_id": dataset_id, "product_pk": product_pk, "batch_id": batch_id,
        "product_name": product["display_name"], "total_reviews": len(rows),
        "analyzed_reviews": analyzed, "failed_reviews": len(rows) - analyzed,
        "counts": counts,
        "percentages": {k: round(v / analyzed * 100, 2) if analyzed else 0.0
                        for k, v in counts.items()},
        "model_versions": sorted(versions), "reviews": predictions,
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "elapsed_seconds": round(perf_counter() - started, 3),
        "percentage_denominator": "successfully_analyzed_reviews",
    }
