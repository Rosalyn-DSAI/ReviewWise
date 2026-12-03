"""Create/read investigation snapshots; approval and task actions remain separate."""
from sqlite3 import Error as SQLiteError
from typing import Annotated, Literal

from fastapi import APIRouter, Depends, Header, HTTPException, Path, Query
from fastapi.responses import JSONResponse

from backend.investigations.api import get_model_provider
from backend.investigations.history import search_history, semantic_matches
from backend.investigations.gemini_summary import SummaryError, generate_summary
from backend.investigations.workflow import ModelInferenceError
from backend.investigations.scoped_workflow import ScopedInvestigationRequest
from backend.investigations.persistence import (
    InvestigationStore, InvestigationConflict, InvestigationIntegrityError,
    create_saved_investigation,
)
from backend.library.scoped_api import get_scoped_library
from backend.library.scoped_store import ScopedProductLibrary

router = APIRouter(tags=["Saved investigations"])
ERRORS = {404: {"description": "Investigation or dataset/product/batch not found."},
          409: {"description": "Idempotency key or source content conflict."},
          422: {"description": "Invalid request or idempotency key."},
          503: {"description": "Storage, source integrity or model unavailable."}}


def execute(operation):
    try:
        return operation()
    except InvestigationConflict as error:
        raise HTTPException(409, detail=str(error)) from error
    except LookupError as error:
        raise HTTPException(404, detail=str(error)) from error
    except ValueError as error:
        raise HTTPException(422, detail=str(error)) from error
    except (InvestigationIntegrityError, ModelInferenceError, SQLiteError) as error:
        raise HTTPException(503, detail="Investigation could not be stored or read safely.") from error


@router.post("/investigations", status_code=201,
             responses={200: {"description": "Original investigation returned for an identical replay."}, **ERRORS})
def create_investigation(
    request: ScopedInvestigationRequest,
    idempotency_key: Annotated[str, Header(alias="Idempotency-Key", min_length=1, max_length=128,
        pattern=r"^[A-Za-z0-9][A-Za-z0-9._:-]{0,127}$")],
    library: ScopedProductLibrary = Depends(get_scoped_library),
    model_provider=Depends(get_model_provider),
):
    """Run the bounded scoped graph and save one immutable result; never approve a task."""
    record, created = execute(lambda: create_saved_investigation(library, request, idempotency_key, model_provider))
    return JSONResponse(status_code=201 if created else 200, content=record | {"replayed": not created})


@router.get("/investigations", responses=ERRORS)
def list_investigations(
    q: str = Query("", max_length=500),
    limit: int = Query(20, ge=1, le=100),
    offset: int = Query(0, ge=0),
    library: ScopedProductLibrary = Depends(get_scoped_library),
):
    return execute(lambda: search_history(library, q=q.strip(), limit=limit, offset=offset))


@router.get("/investigations/duplicates", responses=ERRORS)
def find_duplicate_investigations(
    dataset_id: str = Query(min_length=1, max_length=200),
    batch_id: str = Query(min_length=1, max_length=200),
    product_pk: str = Query(min_length=1, max_length=200),
    question: str = Query(min_length=1, max_length=500),
    include_related: bool = Query(False),
    library: ScopedProductLibrary = Depends(get_scoped_library),
):
    return execute(lambda: search_history(
        library, scope=(dataset_id, batch_id, product_pk), question=question,
        limit=3 if include_related else 5, include_related=include_related,
    ))


@router.post("/investigations/duplicates/semantic", responses=ERRORS)
def find_semantic_duplicates(
    request: ScopedInvestigationRequest,
    library: ScopedProductLibrary = Depends(get_scoped_library),
):
    scope = (request.dataset_id, request.batch_id, request.product_pk)
    return execute(lambda: semantic_matches(library, scope, request.question))


@router.get("/investigations/{investigation_id}", responses=ERRORS)
def get_investigation(
    investigation_id: str = Path(min_length=1, max_length=100),
    library: ScopedProductLibrary = Depends(get_scoped_library),
):
    """Read the saved snapshot without calling retrieval or loading any model."""
    def read():
        store = InvestigationStore(library)
        store.initialize()
        return store.get(investigation_id)
    return execute(read)

# Evidence assessment is distinct from approving a suggestion or creating a task.
from backend.investigations.evidence_report import EvidenceReviewRequest, EvidenceReportStore


@router.get("/investigations/{investigation_id}/report", responses=ERRORS)
def get_evidence_report(
    investigation_id: str = Path(min_length=1, max_length=100),
    library: ScopedProductLibrary = Depends(get_scoped_library),
):
    """Read the latest human-reviewed report, or an explicitly unassessed draft."""
    def read():
        store = EvidenceReportStore(library)
        store.initialize()
        return store.get_report(investigation_id)
    return execute(read)


@router.get("/investigations/{investigation_id}/evidence-reviews", responses=ERRORS)
def list_evidence_review_versions(
    investigation_id: str = Path(min_length=1, max_length=100),
    library: ScopedProductLibrary = Depends(get_scoped_library),
):
    def read():
        store = EvidenceReportStore(library)
        store.initialize()
        return store.list_reviews(investigation_id)
    return execute(read)


@router.get("/investigations/{investigation_id}/evidence-reviews/{evidence_review_id}", responses=ERRORS)
def get_evidence_review_version(
    investigation_id: str = Path(min_length=1, max_length=100),
    evidence_review_id: str = Path(min_length=1, max_length=200),
    library: ScopedProductLibrary = Depends(get_scoped_library),
):
    def read():
        store = EvidenceReportStore(library)
        store.initialize()
        return store.get_review(investigation_id, evidence_review_id)
    return execute(read)


@router.post("/investigations/{investigation_id}/ai-summary", responses=ERRORS)
def draft_evidence_summary(
    investigation_id: str = Path(min_length=1, max_length=100),
    library: ScopedProductLibrary = Depends(get_scoped_library),
):
    """Draft from the saved review snapshot without saving an assessment."""
    report = get_evidence_report(investigation_id, library)
    if report["assessment_status"] != "awaiting_human_review":
        raise HTTPException(409, detail="This investigation has already been reviewed.")
    evidence = report["evidence"][:5]
    if not evidence:
        return {"ai_summary": None}
    try:
        draft = generate_summary(report["question"], evidence, review_fields=True)
        from backend.investigations.ai_provenance import DraftArchive
        archived = execute(lambda: DraftArchive(library).save(investigation_id, draft))
        return {"ai_summary": draft, "ai_draft_record": archived}
    except SummaryError as error:
        raise HTTPException(503, detail=str(error)) from error


@router.post("/investigations/{investigation_id}/evidence-review", status_code=201,
             responses={200: {"description": "Original assessment returned for an identical replay."}, **ERRORS})
def submit_evidence_review(
    request: EvidenceReviewRequest,
    idempotency_key: Annotated[str, Header(alias="Idempotency-Key", min_length=1, max_length=128,
        pattern=r"^[A-Za-z0-9][A-Za-z0-9._:-]{0,127}$")],
    investigation_id: str = Path(min_length=1, max_length=100),
    library: ScopedProductLibrary = Depends(get_scoped_library),
):
    """Record human evidence judgments and assemble a report; never approve a task."""
    def submit():
        store = EvidenceReportStore(library)
        store.initialize()
        return store.submit(investigation_id, idempotency_key, request)
    report, created = execute(submit)
    return JSONResponse(status_code=201 if created else 200, content=report | {"replayed": not created})


@router.get("/investigations/{investigation_id}/task-suggestion", responses=ERRORS)
def get_task_suggestion(
    investigation_id: str = Path(min_length=1, max_length=100),
    library: ScopedProductLibrary = Depends(get_scoped_library),
):
    """Preview a suggestion from the latest saved review; never approve or create a task."""
    from backend.investigations.task_suggestion import prepare_task_suggestion

    def read():
        store = EvidenceReportStore(library)
        store.initialize()
        return prepare_task_suggestion(store.get_report(investigation_id))
    return execute(read)


from backend.investigations.task_approval import (
    TaskApprovalStore, TaskProposalRequest, TaskDecisionRequest,
)


@router.post("/investigations/{investigation_id}/task-proposals", status_code=201,
             responses={200: {"description": "Existing proposal returned for an identical replay."}, **ERRORS})
def save_task_proposal(
    request: TaskProposalRequest,
    idempotency_key: Annotated[str, Header(alias="Idempotency-Key", min_length=1, max_length=128,
        pattern=r"^[A-Za-z0-9][A-Za-z0-9._:-]{0,127}$")],
    investigation_id: str = Path(min_length=1, max_length=100),
    library: ScopedProductLibrary = Depends(get_scoped_library),
):
    """Save an exact reviewed suggestion and pause before any task creation."""
    def save():
        store = TaskApprovalStore(library)
        store.initialize()
        return store.create(investigation_id, idempotency_key, request)
    record, created = execute(save)
    return JSONResponse(status_code=201 if created else 200, content=record | {"replayed": not created})


@router.get("/task-proposals/{proposal_id}", responses=ERRORS)
def get_task_proposal(
    proposal_id: str = Path(min_length=1, max_length=100),
    library: ScopedProductLibrary = Depends(get_scoped_library),
):
    """Reload the saved approval gate after refresh or application restart."""
    def read():
        store = TaskApprovalStore(library)
        store.initialize()
        return store.get(proposal_id)
    return execute(read)


@router.post("/task-proposals/{proposal_id}/decision", status_code=201,
             responses={200: {"description": "Original decision returned for an identical replay."}, **ERRORS})
def decide_task_proposal(
    request: TaskDecisionRequest,
    idempotency_key: Annotated[str, Header(alias="Idempotency-Key", min_length=1, max_length=128,
        pattern=r"^[A-Za-z0-9][A-Za-z0-9._:-]{0,127}$")],
    proposal_id: str = Path(min_length=1, max_length=100),
    library: ScopedProductLibrary = Depends(get_scoped_library),
):
    """Record accept, confirmed edit, or decline; atomically create at most one task."""
    def decide():
        store = TaskApprovalStore(library)
        store.initialize()
        return store.decide(proposal_id, idempotency_key, request)
    record, created = execute(decide)
    return JSONResponse(status_code=201 if created else 200, content=record | {"replayed": not created})


@router.get("/tasks", responses=ERRORS)
def list_tasks(
    q: str = Query("", max_length=500),
    status: Literal["unfinished", "completed", "all"] = "unfinished",
    limit: int = Query(20, ge=1, le=100),
    offset: int = Query(0, ge=0),
    library: ScopedProductLibrary = Depends(get_scoped_library),
):
    return execute(lambda: search_history(
        library, q=q.strip(), task_status=status, limit=limit, offset=offset,
    ))


@router.get("/tasks/{task_id}", responses=ERRORS)
def get_approved_task(
    task_id: str = Path(min_length=1, max_length=100),
    library: ScopedProductLibrary = Depends(get_scoped_library),
):
    """Read confirmed task content and its fixed source citations."""
    def read():
        store = TaskApprovalStore(library)
        store.initialize()
        return store.get_task(task_id)
    return execute(read)


from backend.investigations.task_progress import TaskProgressStore, TaskUpdateRequest


@router.post("/tasks/{task_id}/updates", status_code=201,
             responses={200: {"description": "Original update event returned for an identical replay."}, **ERRORS})
def update_approved_task(
    request: TaskUpdateRequest,
    idempotency_key: Annotated[str, Header(alias="Idempotency-Key", min_length=1, max_length=128,
        pattern=r"^[A-Za-z0-9][A-Za-z0-9._:-]{0,127}$")],
    task_id: str = Path(min_length=1, max_length=100),
    library: ScopedProductLibrary = Depends(get_scoped_library),
):
    """Append one confirmed status/note update; preserve approved content and citations."""
    def update():
        store = TaskProgressStore(library)
        store.initialize()
        return store.update(task_id, idempotency_key, request)
    record, created = execute(update)
    return JSONResponse(status_code=201 if created else 200, content=record | {"replayed": not created})


@router.get("/tasks/{task_id}/history", responses=ERRORS)
def get_task_history(
    task_id: str = Path(min_length=1, max_length=100),
    library: ScopedProductLibrary = Depends(get_scoped_library),
):
    """Read ordered creation/status/note history with the original task and evidence scope."""
    def read():
        store = TaskProgressStore(library)
        store.initialize()
        return store.history(task_id)
    return execute(read)
