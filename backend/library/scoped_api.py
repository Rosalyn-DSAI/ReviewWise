"""Scoped library routes for the local ReviewWise application."""
from functools import lru_cache
from sqlite3 import Error as SQLiteError
from fastapi import APIRouter, Depends, HTTPException, Path, Query

from pydantic import BaseModel, Field

from backend.library.csv_import import MAX_CSV_BYTES, prepare_csv
from backend.library.scoped_store import ScopeConflict, ScopedProductLibrary

router = APIRouter(tags=["Scoped product library"])


@lru_cache(maxsize=1)
def get_scoped_library():
    library = ScopedProductLibrary()
    # Startup creates empty additive tables only; never copies legacy data silently.
    library.initialize()
    return library


def call_scoped(operation):
    try:
        return operation()
    except LookupError as error:
        raise HTTPException(404, detail=str(error)) from error
    except ScopeConflict as error:
        raise HTTPException(409, detail=str(error)) from error
    except ValueError as error:
        raise HTTPException(422, detail=str(error)) from error
    except SQLiteError as error:
        raise HTTPException(503, detail="Scoped library unavailable.") from error


@router.get("/datasets")
def datasets(library: ScopedProductLibrary = Depends(get_scoped_library)):
    return {"datasets": call_scoped(library.list_datasets)}


@router.get("/datasets/{dataset_id}/batches")
def batches(dataset_id: str = Path(min_length=1, max_length=200),
            library: ScopedProductLibrary = Depends(get_scoped_library)):
    return {"dataset_id": dataset_id, "batches": call_scoped(lambda: library.list_batches(dataset_id))}


@router.get("/datasets/{dataset_id}/products")
def products(dataset_id: str = Path(min_length=1, max_length=200),
             batch_id: str = Query(..., min_length=1, max_length=200),
             limit: int = Query(20, ge=1, le=100), offset: int = Query(0, ge=0),
             library: ScopedProductLibrary = Depends(get_scoped_library)):
    return call_scoped(lambda: library.list_scoped_products(dataset_id, batch_id, limit, offset))


@router.get("/datasets/{dataset_id}/products/{product_pk}")
def product(dataset_id: str = Path(min_length=1, max_length=200),
            product_pk: str = Path(min_length=1, max_length=200),
            batch_id: str = Query(..., min_length=1, max_length=200),
            library: ScopedProductLibrary = Depends(get_scoped_library)):
    return call_scoped(lambda: library.get_scoped_product(dataset_id, product_pk, batch_id))


@router.get("/datasets/{dataset_id}/products/{product_pk}/reviews")
def reviews(dataset_id: str = Path(min_length=1, max_length=200),
            product_pk: str = Path(min_length=1, max_length=200),
            batch_id: str = Query(..., min_length=1, max_length=200),
            limit: int = Query(50, ge=1, le=100), offset: int = Query(0, ge=0),
            library: ScopedProductLibrary = Depends(get_scoped_library)):
    return call_scoped(lambda: library.get_scoped_reviews(dataset_id, product_pk, batch_id, limit, offset))


@router.get("/datasets/{dataset_id}/products/{product_pk}/reviews/search")
def search(dataset_id: str = Path(min_length=1, max_length=200),
           product_pk: str = Path(min_length=1, max_length=200),
           batch_id: str = Query(..., min_length=1, max_length=200),
           question: str = Query(..., min_length=1, max_length=500),
           limit: int = Query(5, ge=1, le=20),
           library: ScopedProductLibrary = Depends(get_scoped_library)):
    return call_scoped(lambda: library.search_scoped_reviews(dataset_id, product_pk, batch_id, question, limit))


@router.get("/datasets/{dataset_id}/products/{product_pk}/summary")
def summary(dataset_id: str = Path(min_length=1, max_length=200),
            product_pk: str = Path(min_length=1, max_length=200),
            batch_id: str = Query(..., min_length=1, max_length=200),
            library: ScopedProductLibrary = Depends(get_scoped_library)):
    return call_scoped(lambda: library.scoped_summary(dataset_id, product_pk, batch_id))


@router.get("/datasets/{dataset_id}/products/{product_pk}/reviews/{review_pk}")
def evidence(dataset_id: str = Path(min_length=1, max_length=200),
             product_pk: str = Path(min_length=1, max_length=200),
             review_pk: str = Path(min_length=1, max_length=200),
             batch_id: str = Query(..., min_length=1, max_length=200),
             library: ScopedProductLibrary = Depends(get_scoped_library)):
    return call_scoped(lambda: library.get_evidence(dataset_id, product_pk, batch_id, review_pk))


class CsvPreviewRequest(BaseModel):
    source: str = Field(min_length=1, max_length=200)
    content: str = Field(min_length=1, max_length=MAX_CSV_BYTES)


class CsvCommitRequest(CsvPreviewRequest):
    confirmed_batch_id: str = Field(min_length=1, max_length=200)


@router.post("/csv-import/preview")
def preview_csv(request: CsvPreviewRequest):
    scope, products, reviews = call_scoped(lambda: prepare_csv(request.content, request.source))
    return scope | {
        "products": len(products),
        "reviews": len(reviews),
        "unrated_reviews": sum(r["rating"] is None for r in reviews),
        "examples": [
            {"parent_asin": row["parent_asin"], "rating": row["rating"],
             "review_text": row["review_text"][:250], "review_id": row["review_id"]} for row in reviews[:5]
        ],
    }


@router.post("/csv-import/commit")
def commit_csv(request: CsvCommitRequest,
               library: ScopedProductLibrary = Depends(get_scoped_library)):
    scope, products, reviews = call_scoped(lambda: prepare_csv(request.content, request.source))
    if request.confirmed_batch_id != scope["batch_id"]:
        raise HTTPException(409, detail="CSV or source changed. Preview it again before importing.")
    return call_scoped(lambda: library.import_batch(**scope, products=products, reviews=reviews))


@router.post("/datasets/{dataset_id}/products/{product_pk}/sentiment")
def product_sentiment(dataset_id: str = Path(min_length=1, max_length=200),
                      product_pk: str = Path(min_length=1, max_length=200),
                      batch_id: str = Query(..., min_length=1, max_length=200),
                      library: ScopedProductLibrary = Depends(get_scoped_library)):
    """Analyze all reviews in this product/batch; never train or write to SQLite."""
    from backend.dependencies import get_sentiment_service
    from backend.library.product_sentiment import analyze_product
    # Check scope before trying to load the model.
    call_scoped(lambda: library.get_scoped_product(dataset_id, product_pk, batch_id))
    service = get_sentiment_service()
    return call_scoped(lambda: analyze_product(library, service, dataset_id, product_pk, batch_id))
