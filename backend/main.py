"""ReviewWise HTTP API for the saved, provisional sentiment classifier. 

Run from the repository root: python -m uvicorn backend.main:app --reload
The service loads the existing model once; training does not run in this API.
"""

from typing import Literal

from fastapi import Depends, FastAPI, HTTPException
from pydantic import BaseModel, ConfigDict, Field

from backend.ml.sentiment_service import SentimentService
from backend.dependencies import get_sentiment_service, load_verified_model
from backend.library.api import router as library_router

# Import the local LangGraph investigation preview router.
from backend.investigations.api import router as investigation_router

app = FastAPI(title="ReviewWise API", version="0.1.0")


class PredictionRequest(BaseModel):
    model_config = ConfigDict(json_schema_extra={"examples": [
        {"review_text": "I love this product. It works really well!"}
    ]})
    review_text: str = Field(min_length=1, max_length=10_000)


class PredictionResponse(BaseModel):
    # Illustrative *consistent* values; real responses come from the model.
    model_config = ConfigDict(json_schema_extra={"examples": [{
        "sentiment": "positive", "predicted_label": 1,
        "negative_score": 0.0003, "positive_score": 0.9997,
        "model_version": "provisional-mlp-chi2-5000"
    }]})
    sentiment: Literal["positive", "negative"]
    predicted_label: Literal[0, 1]
    negative_score: float = Field(ge=0, le=1, description="Uncalibrated model score")
    positive_score: float = Field(ge=0, le=1, description="Uncalibrated model score")
    model_version: str


@app.get("/health")
def health(service: SentimentService = Depends(get_sentiment_service)) -> dict:
    """Report readiness only when the verified model is loadable."""
    return {"status": "ready", "model_loaded": True, "model_status": "provisional"}


@app.post(
    "/predict",
    response_model=PredictionResponse,
    responses={
        422: {
            "description": "Review text is missing or does not meet input rules.",
            "content": {"application/json": {"example": {
                "detail": [{
                    "type": "missing", "loc": ["body", "review_text"],
                    "msg": "Field required", "input": {}
                }]
            }}},
        }
    },
)
def predict_sentiment(
    request: PredictionRequest,
    service: SentimentService = Depends(get_sentiment_service),
) -> PredictionResponse:
    """Classify one review using the saved model without retraining."""
    try:
        return PredictionResponse(**service.predict(request.review_text))
    except ValueError as error:
        raise HTTPException(status_code=422, detail=str(error)) from error


# Library routes remain available independently of model readiness.
app.include_router(library_router)

# Register the read-only investigation preview alongside all existing routes.
app.include_router(investigation_router)

# Additive scoped routes coexist with the original preloaded-library endpoints.
from backend.library.scoped_api import router as scoped_library_router
from backend.investigations.scoped_api import router as scoped_investigation_router

app.include_router(scoped_library_router)
app.include_router(scoped_investigation_router)

# Saved investigation snapshots are separate from read-only preview endpoints.
from backend.investigations.persistence_api import router as saved_investigation_router

app.include_router(saved_investigation_router)
