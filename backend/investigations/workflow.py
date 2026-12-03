"""Bounded, local review investigation with optional saved-model inference."""
import math
from typing import Annotated, Callable, TypedDict

from langgraph.graph import END, START, StateGraph
from pydantic import BaseModel, ConfigDict, Field, StringConstraints

from backend.library.store import ProductLibrary


class ModelInferenceError(RuntimeError):
    """The requested saved-model tool could not produce a valid result."""


class InvestigationRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    parent_asin: Annotated[str, StringConstraints(strip_whitespace=True, min_length=3, max_length=30)]
    source_dataset: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=200)]
    question: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=500)]
    limit: int = Field(default=5, ge=1, le=20, strict=True)
    include_sentiment: bool = Field(default=False, strict=True)
    allow_retry: bool = Field(default=True, strict=True)


class InvestigationState(TypedDict, total=False):
    request: dict
    retrieval: dict
    attempts: list[dict]
    retry_count: int
    retry_question: str
    sentiment: dict
    decisions: list[dict]
    trace: list[str]
    result: dict


# Finite word-form variants, not a semantic rewrite or a general stemmer.
WORD_FORMS = (
    ("pump", "pumps"), ("bottle", "bottles"), ("box", "boxes"),
    ("leak", "leaks"), ("cap", "caps"), ("package", "packages"),
)


def retry_query(keywords: list[str]) -> str:
    expanded = set(keywords)
    for forms in WORD_FORMS:
        if expanded.intersection(forms):
            expanded.update(forms)
    return " ".join(sorted(expanded)) if expanded != set(keywords) else ""


def build_investigation_graph(library: ProductLibrary, model_provider: Callable | None = None, *,
                              summary_provider: Callable | None = None):
    def validate_scope(state: InvestigationState) -> dict:
        request = InvestigationRequest.model_validate(state["request"])
        product = library.get_product(request.parent_asin)
        if product is None or product["source_dataset"] != request.source_dataset:
            raise LookupError("Product not found in the requested source.")
        return {"request": request.model_dump(), "trace": ["validate_scope"],
                "attempts": [], "retry_count": 0, "decisions": []}

    def perform_search(state: InvestigationState, question: str, is_retry: bool) -> dict:
        request = state["request"]
        retrieval = library.search_reviews(
            parent_asin=request["parent_asin"], source_dataset=request["source_dataset"],
            question=question, limit=request["limit"],
        )
        evidence = retrieval["evidence"]
        if any(item["parent_asin"] != request["parent_asin"] or
               item["source_dataset"] != request["source_dataset"] for item in evidence):
            raise RuntimeError("Retrieved evidence is outside the requested scope.")
        if len({item["review_id"] for item in evidence}) != len(evidence):
            raise RuntimeError("Retrieved evidence contains duplicate review IDs.")
        attempt = {"attempt": len(state["attempts"]) + 1, "query": question,
                   "keywords": retrieval["keywords"],
                   "searched_reviews": retrieval["searched_reviews"],
                   "matched_reviews": retrieval["matched_reviews"],
                   "returned_reviews": len(evidence)}
        return {"retrieval": retrieval, "attempts": state["attempts"] + [attempt],
                "retry_count": int(is_retry),
                "retry_question": retry_query(retrieval["keywords"]) if not is_retry else "",
                "trace": state["trace"] + ["retry_retrieval" if is_retry else "retrieve_reviews"]}

    def retrieve(state: InvestigationState) -> dict:
        return perform_search(state, state["request"]["question"], False)

    def choose_after_search(state: InvestigationState) -> str:
        if state["retrieval"]["evidence"]:
            return "classify" if state["request"]["include_sentiment"] else "report"
        if state["request"]["allow_retry"] and state["retry_question"]:
            return "retry"
        return "empty"

    def retry_retrieval(state: InvestigationState) -> dict:
        # Only this node retries; no edge returns to it, so at most two searches run.
        update = perform_search(state, state["retry_question"], True)
        update["decisions"] = state["decisions"] + [{
            "action": "retry_retrieval", "reason": "No initial matches; try declared word-form variants.",
            "retry_query": state["retry_question"],
        }]
        return update

    def choose_after_retry(state: InvestigationState) -> str:
        return ("classify" if state["request"]["include_sentiment"] else "report") if state["retrieval"]["evidence"] else "empty"

    def classify(state: InvestigationState) -> dict:
        try:
            if model_provider is None:
                raise ModelInferenceError("No saved-model provider configured.")
            model = model_provider()
            predictions, skipped, versions = [], [], set()
            for item in state["retrieval"]["evidence"]:
                try:
                    prediction = model.predict(item["review_text"])
                except ValueError:
                    skipped.append(item["review_id"])
                    continue
                label = prediction["predicted_label"]
                version = prediction["model_version"]
                if type(label) is not int or label not in (0, 1) or not isinstance(version, str) or not version:
                    raise ModelInferenceError("Saved-model response is invalid.")
                negative_score = prediction["negative_score"]
                positive_score = prediction["positive_score"]
                if any(type(value) not in (int, float) or not math.isfinite(value)
                       or not 0 <= value <= 1 for value in (negative_score, positive_score)):
                    raise ModelInferenceError("Saved-model scores are invalid.")
                if not math.isclose(negative_score + positive_score, 1.0, abs_tol=0.0002):
                    raise ModelInferenceError("Saved-model class scores must sum to one.")
                if (label == 0 and negative_score < positive_score) or (label == 1 and positive_score < negative_score):
                    raise ModelInferenceError("Saved-model label disagrees with class scores.")
                versions.add(version)
                predictions.append({"review_id": item["review_id"],
                                    "source_row": item["source_row"],
                                    "predicted_label": label,
                                    "model_version": version,
                                    "negative_score": negative_score,
                                    "positive_score": positive_score,
                                    "sentiment": "positive" if label else "negative"})
            if len(versions) > 1:
                raise ModelInferenceError("Mixed model versions in one analysis.")
        except Exception as error:
            raise ModelInferenceError("Saved sentiment model unavailable or inference failed.") from error
        sentiment = {
            "status": "completed" if predictions else "no_eligible_reviews",
            "scope": "returned_evidence_only",
            "model_version": next(iter(versions), None),
            "score_basis": "uncalibrated_softmax_class_scores",
            "scores_calibrated": False,
            "input_reviews": len(state["retrieval"]["evidence"]),
            "processed_reviews": len(predictions),
            "count_denominator": len(predictions),
            "predicted_positive": sum(p["predicted_label"] == 1 for p in predictions),
            "predicted_negative": sum(p["predicted_label"] == 0 for p in predictions),
            "skipped_review_ids": skipped, "review_predictions": predictions,
            "limitations": "Provisional predictions on returned evidence only; not product-wide "
                           "sentiment, calibrated confidence, issue prevalence or held-out evaluation.",
        }
        return {"sentiment": sentiment, "trace": state["trace"] + ["classify_evidence"],
                "decisions": state["decisions"] + [{"action": "classify_evidence",
                    "reason": "Explicitly requested sentiment for returned evidence."}]}

    def assemble(state: InvestigationState, has_matches: bool) -> dict:
        retrieval = state["retrieval"]
        node = "prepare_evidence_preview" if has_matches else "report_insufficient_evidence"
        trace = state["trace"] + [node]
        decisions = state["decisions"] + [{
            "action": node,
            "reason": "Keyword examples found; semantic relevance is unverified." if has_matches else
                      "No matches; retry disabled, unavailable or exhausted. Ask for a specific term.",
        }]
        result = {
            **state["request"], "workflow_version": "local-keyword-preview-v2",
            "report_type": "deterministic_template", "llm_used": False, "persisted": False,
            "status": "keyword_evidence_found" if has_matches else "insufficient_evidence",
            "summary": (
                "Keyword-matching review examples were retrieved. Read the original texts "
                "to assess relevance and differing customer experiences." if has_matches else
                "No keyword matches were found under the recorded queries in this product/source "
                "sample. Try a specific English term or inspect the original reviews. "
                "This does not prove that no relevant evidence exists."
            ),
            # Counts describe the final attempt, not a sum over repeated searches.
            "statistics": {"basis": "final_query_keyword_matching_in_scoped_local_sample",
                           "searched_reviews": retrieval["searched_reviews"],
                           "matched_reviews": retrieval["matched_reviews"],
                           "returned_reviews": len(retrieval["evidence"])},
            "retrieval_method": retrieval["method"], "keywords": retrieval["keywords"],
            "evidence": retrieval["evidence"], "retry_count": state["retry_count"],
            "retrieval_attempts": state["attempts"], "trace": trace, "decisions": decisions,
            "sentiment": state.get("sentiment", {
                "status": "not_requested" if not state["request"]["include_sentiment"] else
                          "not_run_no_evidence", "scope": "returned_evidence_only"}),
            "limitations": [retrieval["limitations"],
                "At most one retry uses a finite word-form dictionary; it is not semantic retrieval.",
                "Keyword matches are not verified complaints or product defects. Semantic relevance "
                "and contradictory experiences are not assessed automatically.",
                "Statistics use the final query; searches must not be added together. Sentiment, "
                "when requested, covers returned evidence only and is not complaint prevalence.",
                "No LLM, persisted investigation, human approval or tasks are implemented. "
                "Multi-import dataset identity remains pending."],
        }
        return {"result": result, "trace": trace}

    def report(state: InvestigationState) -> dict:
        return assemble(state, True)

    def abstain(state: InvestigationState) -> dict:
        return assemble(state, False)

    graph = StateGraph(InvestigationState)
    for name, func in [("validate_scope", validate_scope), ("retrieve_reviews", retrieve),
                       ("retry_retrieval", retry_retrieval),
                       ("classify_evidence", classify), ("prepare_evidence_preview", report),
                       ("report_insufficient_evidence", abstain)]:
        graph.add_node(name, func)
    graph.add_edge(START, "validate_scope")
    graph.add_edge("validate_scope", "retrieve_reviews")
    graph.add_conditional_edges("retrieve_reviews", choose_after_search, {
        "classify": "classify_evidence", "report": "prepare_evidence_preview",
        "retry": "retry_retrieval", "empty": "report_insufficient_evidence"})
    graph.add_conditional_edges("retry_retrieval", choose_after_retry, {
        "classify": "classify_evidence", "report": "prepare_evidence_preview",
        "empty": "report_insufficient_evidence"})
    graph.add_edge("classify_evidence", "prepare_evidence_preview")
    if summary_provider is None:
        graph.add_edge("prepare_evidence_preview", END)
    else:
        def draft_summary(state: InvestigationState) -> dict:
            result = state["result"]
            summary = summary_provider(result["question"], result["evidence"])
            return {"result": result | {"ai_summary": summary, "llm_used": True}}

        graph.add_node("draft_ai_summary", draft_summary)
        graph.add_edge("prepare_evidence_preview", "draft_ai_summary")
        graph.add_edge("draft_ai_summary", END)
    graph.add_edge("report_insufficient_evidence", END)
    return graph.compile()


def run_investigation(library: ProductLibrary, request: InvestigationRequest,
                      model_provider: Callable | None = None, *,
                      summary_provider: Callable | None = None) -> dict:
    graph = build_investigation_graph(library, model_provider, summary_provider=summary_provider)
    state = graph.invoke({"request": request.model_dump()}, {"recursion_limit": 12})
    return state["result"]
