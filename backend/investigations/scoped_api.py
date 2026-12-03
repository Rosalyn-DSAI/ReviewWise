"""Dataset/product/batch investigation preview; no LLM or business writes."""
from fastapi import APIRouter, Depends, HTTPException

from backend.investigations.api import get_model_provider
from backend.investigations.gemini_summary import SummaryError, generate_summary
from backend.investigations.workflow import ModelInferenceError
from backend.investigations.scoped_workflow import ScopedInvestigationRequest, run_scoped_investigation
from backend.library.scoped_api import call_scoped, get_scoped_library
from backend.library.scoped_store import ScopedProductLibrary

router = APIRouter(tags=["Scoped investigation preview"])


@router.post("/investigations/scoped-preview")
def scoped_preview(request: ScopedInvestigationRequest,
                   library: ScopedProductLibrary = Depends(get_scoped_library),
                   model_provider=Depends(get_model_provider)):
    try:
        return call_scoped(lambda: run_scoped_investigation(library, request, model_provider))
    except ModelInferenceError as error:
        raise HTTPException(503, detail=str(error)) from error


@router.post("/investigations/scoped-summary")
def scoped_summary(request: ScopedInvestigationRequest,
                   library: ScopedProductLibrary = Depends(get_scoped_library)):
    if request.limit > 5:
        raise HTTPException(422, detail="Gemini drafts support up to five reviews.")
    try:
        result = call_scoped(lambda: run_scoped_investigation(
            library, request.model_copy(update={"include_sentiment": False}),
            summary_provider=generate_summary,
        ))
    except SummaryError as error:
        raise HTTPException(503, detail=str(error)) from error
    return {"ai_summary": result.get("ai_summary")}
