"""HTTP endpoint for the bounded local investigation preview."""
from typing import Callable

from fastapi import APIRouter, Depends, HTTPException

from backend.dependencies import get_sentiment_service
from backend.library.api import get_product_library
from backend.library.store import ProductLibrary
from backend.investigations.workflow import (
    InvestigationRequest, ModelInferenceError, run_investigation,
)

router = APIRouter(prefix="/investigations", tags=["Investigation preview"])


def get_model_provider() -> Callable:
    """Return a lazy loader; ordinary retrieval does not load model artifacts."""
    return get_sentiment_service


@router.post("/preview", responses={
    404: {"description": "Product not found in the requested source."},
    422: {"description": "Invalid request or no usable English search terms."},
    503: {"description": "Requested sentiment model unavailable or inference failed."},
})
def preview_investigation(
    request: InvestigationRequest,
    library: ProductLibrary = Depends(get_product_library),
    model_provider: Callable = Depends(get_model_provider),
) -> dict:
    """Retrieve, optionally retry and classify evidence, without persistent writes."""
    try:
        return run_investigation(library, request, model_provider)
    except ModelInferenceError as error:
        raise HTTPException(status_code=503, detail=str(error)) from error
    except LookupError as error:
        raise HTTPException(status_code=404, detail=str(error)) from error
    except ValueError as error:
        raise HTTPException(status_code=422, detail=str(error)) from error
