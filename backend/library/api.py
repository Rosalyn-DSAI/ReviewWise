"""Product-library routes: source-linked reviews and bounded sentiment analysis."""
from functools import lru_cache
from typing import Literal

from fastapi import APIRouter, Depends, HTTPException, Path, Query

from backend.library.store import ProductLibrary
from backend.dependencies import get_sentiment_service
from backend.ml.sentiment_service import SentimentService

router = APIRouter(tags=["Product library"])


@lru_cache(maxsize=1)
def get_product_library() -> ProductLibrary:
    library = ProductLibrary()
    library.initialize()  # Empty library is distinguishable from missing-model errors.
    return library


def require_product(library: ProductLibrary, parent_asin: str) -> dict:
    product = library.get_product(parent_asin)
    if product is None:
        raise HTTPException(status_code=404, detail="Product not found in preloaded library")
    return product


@router.get("/library/health")
def library_health(library: ProductLibrary = Depends(get_product_library)) -> dict:
    """Report library status independently of the sentiment model."""
    from sqlite3 import Error as SQLiteError

    try:
        counts = library.counts()
    except SQLiteError as error:
        raise HTTPException(status_code=503, detail="Product library unavailable") from error
    return {"status": "ready" if counts["products"] else "empty", **counts}


@router.get("/products")
def list_products(
    limit: int = Query(20, ge=1, le=100),
    offset: int = Query(0, ge=0),
    search: str = Query("", max_length=60),
    library: ProductLibrary = Depends(get_product_library),
) -> dict:
    return library.list_products(limit=limit, offset=offset, search=search)


@router.get("/products/{parent_asin}")
def get_product(
    parent_asin: str = Path(min_length=3, max_length=30),
    library: ProductLibrary = Depends(get_product_library),
) -> dict:
    return require_product(library, parent_asin)


@router.get("/products/{parent_asin}/reviews")
def get_product_reviews(
    parent_asin: str,
    limit: int = Query(50, ge=1, le=100),
    offset: int = Query(0, ge=0),
    sort_by: Literal["recent", "helpful"] = "recent",
    library: ProductLibrary = Depends(get_product_library),
) -> dict:
    require_product(library, parent_asin)
    return library.get_reviews(parent_asin, limit, offset, sort_by)


@router.get("/products/{parent_asin}/summary")
def get_rating_summary(
    parent_asin: str,
    library: ProductLibrary = Depends(get_product_library),
) -> dict:
    require_product(library, parent_asin)
    return library.rating_summary(parent_asin)


@router.get("/products/{parent_asin}/sentiment")
def get_model_sentiment(
    parent_asin: str,
    library: ProductLibrary = Depends(get_product_library),
    model: SentimentService = Depends(get_sentiment_service),
) -> dict:
    """Run provisional predictions on a bounded set of source-linked reviews.

    This is an application demo, not official held-out model evaluation.
    """
    product = require_product(library, parent_asin)
    page = library.get_reviews(parent_asin, limit=200, offset=0)
    classified, skipped = [], []

    for review in page["reviews"]:
        try:
            result = model.predict(review["review_text"])
        except ValueError:
            skipped.append(review["review_id"])
            continue
        classified.append({
            "review_id": review["review_id"],
            "source_row": review["source_row"],
            "sentiment": result["sentiment"],
            "predicted_label": result["predicted_label"],
        })

    return {
        "parent_asin": parent_asin,
        "product": product["display_name"],
        "model_version": "provisional-mlp-chi2-5000",
        "basis": "provisional_model_predictions_not_verified_customer_intent",
        "total_reviews": page["total_reviews"],
        "processed_reviews": len(classified),
        "skipped_review_ids": skipped,
        "truncated": page["total_reviews"] > 200,
        "predicted_positive": sum(r["predicted_label"] == 1 for r in classified),
        "predicted_negative": sum(r["predicted_label"] == 0 for r in classified),
        "review_predictions": classified,
        "coverage_note": (
            "Only sampled reviews in the local product library were assessed. "
            "Model scores are not calibrated; the test split is not evaluated here."
        ),
    }


# Begin changes: add keyword retrieval without sentiment-model or external LLM dependencies.
@router.get("/products/{parent_asin}/reviews/search", tags=["Review retrieval"])
def search_product_reviews(
    parent_asin: str = Path(min_length=3, max_length=30),
    source_dataset: str = Query(..., min_length=1, max_length=200),
    question: str = Query(..., min_length=1, max_length=500),
    limit: int = Query(5, ge=1, le=20),
    library: ProductLibrary = Depends(get_product_library),
) -> dict:
    """Retrieve source-linked keyword matches from the preloaded library."""
    try:
        return library.search_reviews(
            parent_asin=parent_asin,
            source_dataset=source_dataset,
            question=question,
            limit=limit,
        )
    # Return 404 for unknown products or source mismatches, and 422 for queries without valid terms.
    except LookupError as error:
        raise HTTPException(status_code=404, detail=str(error)) from error
    except ValueError as error:
        raise HTTPException(status_code=422, detail=str(error)) from error
# End changes.
