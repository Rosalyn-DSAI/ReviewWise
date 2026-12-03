"""Shared, cached ML dependency for API routes; models never train on requests."""
import logging
from functools import lru_cache

from fastapi import HTTPException

from backend.ml.sentiment_service import SentimentService
from scripts.model_artifacts import verify_manifest

logger = logging.getLogger(__name__)


@lru_cache(maxsize=1)
def load_verified_model() -> SentimentService:
    verify_manifest()
    return SentimentService()


def get_sentiment_service() -> SentimentService:
    try:
        return load_verified_model()
    except Exception as error:
        logger.exception("ReviewWise sentiment model could not be loaded")
        raise HTTPException(status_code=503, detail="Sentiment model unavailable") from error
