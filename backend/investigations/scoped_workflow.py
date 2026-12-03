"""Use the bounded local graph through a mandatory, immutable batch scope."""
from typing import Annotated
from pydantic import BaseModel, ConfigDict, Field, StringConstraints

from backend.investigations.workflow import InvestigationRequest, run_investigation
from backend.library.scoped_store import ScopedProductLibrary

ScopeId = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=200)]


class ScopedInvestigationRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    dataset_id: ScopeId
    product_pk: ScopeId
    batch_id: ScopeId
    question: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=500)]
    limit: int = Field(default=5, ge=1, le=20, strict=True)
    include_sentiment: bool = Field(default=False, strict=True)
    allow_retry: bool = Field(default=True, strict=True)


class ScopedInvestigationView:
    """Adapter that never falls back to legacy or unscoped library operations."""
    def __init__(self, library, request):
        self.library = library
        self.scope = {k: getattr(request, k) for k in ("dataset_id", "product_pk", "batch_id")}
        self.product = library.get_scoped_product(**self.scope)

    def get_product(self, parent_asin):
        if parent_asin != self.product["parent_asin"]:
            raise LookupError("Product does not belong to this investigation scope.")
        return dict(self.product)

    def search_reviews(self, parent_asin, source_dataset, question, limit=5):
        if (parent_asin != self.product["parent_asin"] or
                source_dataset != self.product["source_dataset"]):
            raise LookupError("Product/source does not belong to this investigation scope.")
        result = self.library.search_scoped_reviews(**self.scope, question=question, limit=limit)
        if any(result.get(k) != v for k, v in self.scope.items()):
            raise RuntimeError("Search response scope mismatch.")
        for item in result["evidence"]:
            if any(item.get(k) != v for k, v in self.scope.items()):
                raise RuntimeError("Evidence dataset/product/batch scope mismatch.")
            if item.get("review_pk") is None:
                raise RuntimeError("Evidence is missing its internal identity.")
        return result


def run_scoped_investigation(library: ScopedProductLibrary,
                             request: ScopedInvestigationRequest, model_provider=None, *,
                             summary_provider=None):
    view = ScopedInvestigationView(library, request)
    # Internal graph input is derived from the validated scope, never caller aliases.
    legacy_request = InvestigationRequest(
        parent_asin=view.product["parent_asin"], source_dataset=view.product["source_dataset"],
        question=request.question, limit=request.limit,
        include_sentiment=request.include_sentiment, allow_retry=request.allow_retry)
    result = run_investigation(view, legacy_request, model_provider, summary_provider=summary_provider)
    result.update(view.scope)
    result["workflow_version"] = "local-scoped-keyword-preview-v3"
    result["scope_basis"] = "explicit_dataset_product_batch"
    result["limitations"][-1] = (
        "This preview is not saved. No LLM, formal human approval or tasks are implemented. "
        "Dataset/product/batch scoping is implemented in additive tables; "
        "authentication, private uploads and tenant authorization are not implemented.")
    for attempt in result["retrieval_attempts"]:
        attempt.update(view.scope)
    for prediction in result["sentiment"].get("review_predictions", []):
        item = next(e for e in result["evidence"] if e["review_id"] == prediction["review_id"])
        prediction.update(view.scope | {"review_pk": item["review_pk"]})
    return result
