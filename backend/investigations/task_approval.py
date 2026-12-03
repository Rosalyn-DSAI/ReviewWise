"""SQLite-backed human approval gate with atomic, idempotent task creation.

A proposal ID is the stable resume identity. Graph execution stops after saving
an awaiting proposal; a later decision request reloads that exact snapshot.
"""
from contextlib import closing
from datetime import datetime, timezone
import json
from typing import Annotated, Literal, TypedDict
import uuid

from langgraph.graph import END, START, StateGraph
from pydantic import BaseModel, ConfigDict, StringConstraints, model_validator

from backend.investigations.evidence_report import EvidenceReportStore
from backend.investigations.persistence import (
    InvestigationConflict, InvestigationIntegrityError, canonical, digest,
)
from backend.investigations.task_suggestion import prepare_task_suggestion

Identity = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=200)]
Title = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=200)]
Description = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=4000)]


class TaskProposalRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    evidence_review_id: Identity


class TaskDecisionRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    action: Literal["accept", "edit", "decline"]
    edited_title: Title | None = None
    edited_description: Description | None = None
    note: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=2000)] | None = None

    @model_validator(mode="after")
    def require_confirmed_edit(self):
        if self.action == "edit":
            if self.edited_title is None or self.edited_description is None:
                raise ValueError("Confirm both edited_title and edited_description when choosing edit.")
        elif self.edited_title is not None or self.edited_description is not None:
            raise ValueError("Edited content is allowed only for action edit.")
        return self


def decide_task_content(suggestion, request):
    """Route an explicit human decision; no source text can choose this branch."""
    class DecisionState(TypedDict, total=False):
        action: str
        content: dict | None
        trace: list[str]

    def validate(state):
        return {"trace": ["validate_explicit_human_decision"]}

    def accept(state):
        return {"content": {"title": suggestion["title"], "description": suggestion["description"]},
                "trace": state["trace"] + ["use_confirmed_original_content"]}

    def edit(state):
        return {"content": {"title": request.edited_title, "description": request.edited_description},
                "trace": state["trace"] + ["use_confirmed_edited_content"]}

    def decline(state):
        return {"content": None, "trace": state["trace"] + ["decline_without_task"]}

    graph = StateGraph(DecisionState)
    graph.add_node("validate_explicit_human_decision", validate)
    for name, node in (("accept", accept), ("edit", edit), ("decline", decline)):
        graph.add_node(name, node)
        graph.add_edge(name, END)
    graph.add_edge(START, "validate_explicit_human_decision")
    graph.add_conditional_edges("validate_explicit_human_decision", lambda state: state["action"],
                                {action: action for action in ("accept", "edit", "decline")})
    return graph.compile().invoke({"action": request.action}, {"recursion_limit": 6})


SCHEMA = """
CREATE UNIQUE INDEX IF NOT EXISTS rw_evidence_review_owner
    ON rw_evidence_reviews(evidence_review_id,investigation_id);
CREATE TABLE IF NOT EXISTS rw_task_proposals (
    proposal_id TEXT PRIMARY KEY,
    investigation_id TEXT NOT NULL,
    evidence_review_id TEXT NOT NULL UNIQUE,
    dataset_id TEXT NOT NULL,
    product_pk TEXT NOT NULL,
    batch_id TEXT NOT NULL,
    idempotency_key TEXT NOT NULL,
    request_json TEXT NOT NULL,
    suggestion_json TEXT NOT NULL,
    suggestion_sha256 TEXT NOT NULL,
    created_at TEXT NOT NULL,
    UNIQUE(investigation_id,idempotency_key),
    FOREIGN KEY(investigation_id,dataset_id,product_pk,batch_id)
        REFERENCES rw_investigations(investigation_id,dataset_id,product_pk,batch_id),
    FOREIGN KEY(evidence_review_id,investigation_id)
        REFERENCES rw_evidence_reviews(evidence_review_id,investigation_id)
);
CREATE TABLE IF NOT EXISTS rw_task_decisions (
    decision_id TEXT PRIMARY KEY,
    proposal_id TEXT NOT NULL UNIQUE REFERENCES rw_task_proposals(proposal_id),
    idempotency_key TEXT NOT NULL,
    request_json TEXT NOT NULL,
    request_sha256 TEXT NOT NULL,
    action TEXT NOT NULL CHECK(action IN ('accept','edit','decline')),
    created_at TEXT NOT NULL,
    UNIQUE(proposal_id,decision_id)
);
CREATE TABLE IF NOT EXISTS rw_tasks (
    task_id TEXT PRIMARY KEY,
    proposal_id TEXT NOT NULL UNIQUE REFERENCES rw_task_proposals(proposal_id),
    decision_id TEXT NOT NULL UNIQUE,
    content_json TEXT NOT NULL,
    content_sha256 TEXT NOT NULL,
    created_at TEXT NOT NULL,
    FOREIGN KEY(proposal_id,decision_id)
        REFERENCES rw_task_decisions(proposal_id,decision_id)
);
"""


def now():
    return datetime.now(timezone.utc).isoformat()


class TaskApprovalStore:
    """A persisted state gate; decision and optional task commit together."""
    def __init__(self, library):
        self.library = library
        self.reports = EvidenceReportStore(library)

    def initialize(self):
        self.reports.initialize()
        with closing(self.library.connect()) as c, c:
            c.execute("BEGIN IMMEDIATE")
            for statement in SCHEMA.split(";"):
                if statement.strip():
                    c.execute(statement)

    def _report(self, c, investigation_id, evidence_review_id):
        inv = c.execute("SELECT * FROM rw_investigations WHERE investigation_id=?",
                        (investigation_id,)).fetchone()
        if inv is None:
            raise LookupError("Investigation not found.")
        row = c.execute("SELECT * FROM rw_evidence_reviews WHERE investigation_id=? AND evidence_review_id=?",
                        (investigation_id, evidence_review_id)).fetchone()
        if row is None:
            raise LookupError("Evidence review not found in this investigation.")
        record = self.reports.investigations._decode(c, inv)
        return self.reports._decode(row, record)

    def _latest_review(self, c, investigation_id):
        row = c.execute("SELECT evidence_review_id FROM rw_evidence_reviews WHERE investigation_id=? "
                        "ORDER BY review_number DESC LIMIT 1", (investigation_id,)).fetchone()
        return row[0] if row else None

    def _proposal_row(self, c, proposal_id):
        row = c.execute("SELECT * FROM rw_task_proposals WHERE proposal_id=?", (proposal_id,)).fetchone()
        if row is None:
            raise LookupError("Task proposal not found.")
        return row

    def _snapshot(self, c, row):
        if digest(row["suggestion_json"]) != row["suggestion_sha256"]:
            raise InvestigationIntegrityError("Task proposal snapshot integrity mismatch.")
        try:
            preview = json.loads(row["suggestion_json"])
            request = TaskProposalRequest.model_validate_json(row["request_json"])
            if request.evidence_review_id != row["evidence_review_id"]:
                raise ValueError("Review identity mismatch.")
            report = self._report(c, row["investigation_id"], row["evidence_review_id"])
            if preview != prepare_task_suggestion(report) or preview["suggestion"] is None:
                raise ValueError("Suggestion differs from its reviewed evidence.")
            if any(preview[k] != row[k] for k in ("dataset_id", "product_pk", "batch_id")):
                raise ValueError("Proposal scope mismatch.")
        except (ValueError, KeyError, TypeError) as error:
            raise InvestigationIntegrityError("Task proposal snapshot is invalid.") from error
        return preview

    def _task_content(self, preview, title, description):
        return {"title": title, "description": description,
                "citation_review_pks": preview["suggestion"]["citation_review_pks"],
                "evidence": preview["suggestion"]["evidence"]}

    def _decode(self, c, row):
        preview = self._snapshot(c, row)
        decision = c.execute("SELECT * FROM rw_task_decisions WHERE proposal_id=?",
                             (row["proposal_id"],)).fetchone()
        task = c.execute("SELECT * FROM rw_tasks WHERE proposal_id=?", (row["proposal_id"],)).fetchone()
        decision_body, task_body, status = None, None, "awaiting_approval"
        if decision:
            try:
                if digest(decision["request_json"]) != decision["request_sha256"]:
                    raise ValueError("Decision hash mismatch.")
                request = TaskDecisionRequest.model_validate_json(decision["request_json"])
                if request.action != decision["action"]:
                    raise ValueError("Decision action mismatch.")
                if (task is not None) != (request.action != "decline"):
                    raise ValueError("Decision/task state mismatch.")
                status = {"accept": "accepted", "edit": "edited", "decline": "declined"}[request.action]
                decision_body = {"decision_id": decision["decision_id"], **request.model_dump(),
                                 "decided_at": decision["created_at"]}
                if task:
                    original = preview["suggestion"]
                    expected = self._task_content(preview,
                        request.edited_title if request.action == "edit" else original["title"],
                        request.edited_description if request.action == "edit" else original["description"])
                    if (task["decision_id"] != decision["decision_id"] or
                            digest(task["content_json"]) != task["content_sha256"] or
                            json.loads(task["content_json"]) != expected):
                        raise ValueError("Task differs from confirmed content.")
                    task_body = {"task_id": task["task_id"], "created_at": task["created_at"],
                                 "status": "open", **expected}
                    from backend.investigations.task_progress import read_progress
                    progress, _ = read_progress(c, task_body)
                    task_body.update(progress)
            except (ValueError, KeyError, TypeError) as error:
                raise InvestigationIntegrityError("Stored task decision is invalid.") from error
        elif task:
            raise InvestigationIntegrityError("A task exists without a human decision.")
        return {**{k: row[k] for k in ("proposal_id", "investigation_id", "evidence_review_id",
                                       "dataset_id", "product_pk", "batch_id", "created_at")},
                "thread_id": row["proposal_id"], "gate_type": "sqlite_persisted_state_gate",
                "persisted": True, "status": status, "llm_used": False,
                "approved": status in ("accepted", "edited"), "task_created": task_body is not None,
                "suggestion": preview["suggestion"], "review_number": preview["review_number"],
                "decision": decision_body, "task": task_body,
                "limitations": ["Approval is an explicit local user decision; reviewer authentication is not implemented.",
                                "This gate references a fixed evidence review and sampled source records, not verified defects."]}

    def create(self, investigation_id, key, request):
        request_json = canonical(request.model_dump())
        with closing(self.library.connect()) as c, c:
            c.execute("BEGIN IMMEDIATE")
            existing = c.execute("SELECT * FROM rw_task_proposals WHERE investigation_id=? AND idempotency_key=?",
                                 (investigation_id, key)).fetchone()
            if existing:
                if existing["request_json"] != request_json:
                    raise InvestigationConflict("Proposal Idempotency-Key was used for a different request.")
                return self._decode(c, existing), False
            report = self._report(c, investigation_id, request.evidence_review_id)
            if self._latest_review(c, investigation_id) != request.evidence_review_id:
                raise InvestigationConflict("Use the latest evidence review when preparing a proposal.")
            preview = prepare_task_suggestion(report)
            if preview["suggestion"] is None:
                raise InvestigationConflict("A sufficient saved human evidence review is required.")
            if c.execute("SELECT 1 FROM rw_task_proposals WHERE evidence_review_id=?",
                         (request.evidence_review_id,)).fetchone():
                raise InvestigationConflict("A proposal already exists for this evidence review; read the existing proposal.")
            proposal_id = "TP-" + uuid.uuid4().hex
            text = canonical(preview)
            c.execute("""INSERT INTO rw_task_proposals(proposal_id,investigation_id,evidence_review_id,
                dataset_id,product_pk,batch_id,idempotency_key,request_json,suggestion_json,suggestion_sha256,created_at)
                VALUES (?,?,?,?,?,?,?,?,?,?,?)""", (proposal_id, investigation_id, request.evidence_review_id,
                report["dataset_id"], report["product_pk"], report["batch_id"], key, request_json, text, digest(text), now()))
            return self._decode(c, self._proposal_row(c, proposal_id)), True

    def get(self, proposal_id):
        with closing(self.library.connect()) as c:
            c.execute("BEGIN")
            return self._decode(c, self._proposal_row(c, proposal_id))

    def decide(self, proposal_id, key, request):
        request_json = canonical(request.model_dump())
        with closing(self.library.connect()) as c, c:
            # Serialize competing decisions and commit the decision/task together.
            c.execute("BEGIN IMMEDIATE")
            row = self._proposal_row(c, proposal_id)
            before = self._decode(c, row)
            existing = c.execute("SELECT * FROM rw_task_decisions WHERE proposal_id=?", (proposal_id,)).fetchone()
            if existing:
                if existing["idempotency_key"] == key and existing["request_json"] == request_json:
                    return before, False
                raise InvestigationConflict("This proposal already has a final decision.")
            if request.action != "decline" and self._latest_review(c, row["investigation_id"]) != row["evidence_review_id"]:
                raise InvestigationConflict("Evidence review changed; review a proposal based on the latest assessment.")
            result = decide_task_content(before["suggestion"], request)
            decision_id, timestamp = "TD-" + uuid.uuid4().hex, now()
            c.execute("""INSERT INTO rw_task_decisions(decision_id,proposal_id,idempotency_key,
                request_json,request_sha256,action,created_at) VALUES (?,?,?,?,?,?,?)""",
                (decision_id, proposal_id, key, request_json, digest(request_json), request.action, timestamp))
            if result["content"] is not None:
                content = canonical(self._task_content(self._snapshot(c, row), **result["content"]))
                c.execute("""INSERT INTO rw_tasks(task_id,proposal_id,decision_id,content_json,
                    content_sha256,created_at) VALUES (?,?,?,?,?,?)""",
                    ("T-" + uuid.uuid4().hex, proposal_id, decision_id, content, digest(content), timestamp))
            return self._decode(c, row), True

    def get_task(self, task_id):
        with closing(self.library.connect()) as c:
            c.execute("BEGIN")
            task = c.execute("SELECT proposal_id FROM rw_tasks WHERE task_id=?", (task_id,)).fetchone()
            if task is None:
                raise LookupError("Task not found.")
            gate = self._decode(c, self._proposal_row(c, task["proposal_id"]))
            return {**gate["task"], **{k: gate[k] for k in ("proposal_id", "investigation_id",
                    "evidence_review_id", "dataset_id", "product_pk", "batch_id")}, "persisted": True}
