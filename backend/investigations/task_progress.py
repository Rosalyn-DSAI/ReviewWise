"""Approved-task progress and append-only status/note history in SQLite."""
from contextlib import closing
from datetime import datetime, timezone
import json
from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field, StringConstraints, model_validator

from backend.investigations.persistence import InvestigationConflict, InvestigationIntegrityError, canonical, digest

STATUS_LABELS = {"open": "To Do", "in_progress": "In Progress", "completed": "Completed"}
TRANSITIONS = {"open": {"in_progress"}, "in_progress": {"completed"}, "completed": set()}


class TaskUpdateRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    expected_revision: int = Field(ge=0, strict=True)
    status: Literal["open", "in_progress", "completed"] | None = None
    note: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=2000)] | None = None

    @model_validator(mode="after")
    def require_change(self):
        if self.status is None and self.note is None:
            raise ValueError("Provide a target status or a nonblank note.")
        return self


SCHEMA = """
CREATE TABLE IF NOT EXISTS rw_task_updates (
    task_id TEXT NOT NULL REFERENCES rw_tasks(task_id),
    revision INTEGER NOT NULL CHECK(revision >= 1),
    idempotency_key TEXT NOT NULL,
    request_json TEXT NOT NULL,
    request_sha256 TEXT NOT NULL,
    event_json TEXT NOT NULL,
    event_sha256 TEXT NOT NULL,
    previous_event_sha256 TEXT NOT NULL,
    created_at TEXT NOT NULL,
    PRIMARY KEY(task_id,revision),
    UNIQUE(task_id,idempotency_key)
);
"""


def make_event(task_id, revision, current_status, request, timestamp, previous_hash):
    target = request.status or current_status
    if request.status is not None and target not in TRANSITIONS[current_status]:
        raise InvestigationConflict("Allowed transitions are open -> in_progress -> completed; use note-only updates to add remarks without changing status.")
    return {"task_id": task_id, "revision": revision,
            "event_type": "status_changed" if request.status is not None else "note_added",
            "from_status": current_status, "to_status": target,
            "note": request.note, "created_at": timestamp,
            "previous_event_sha256": previous_hash}


def read_progress(c, task):
    """Derive current state from validated events; do not alter approval snapshots."""
    content = {key: task[key] for key in
               ("title", "description", "citation_review_pks", "evidence")}
    creation = {"task_id": task["task_id"], "revision": 0,
                "event_type": "created_from_approval", "from_status": None, "to_status": "open",
                "note": None, "created_at": task["created_at"],
                "approved_content_sha256": digest(canonical(content)), "previous_event_sha256": None}
    creation["event_sha256"] = digest(canonical(creation))
    history = [creation]
    state = {"status": "open", "status_label": "To Do", "revision": 0,
             "updated_at": task["created_at"], "latest_note": None}
    # Existing approved tasks need no backfill or mutation when the patch is installed.
    exists = c.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='rw_task_updates'").fetchone()
    if not exists:
        return state, history
    rows = c.execute("SELECT * FROM rw_task_updates WHERE task_id=? ORDER BY revision",
                     (task["task_id"],)).fetchall()
    for row in rows:
        try:
            if (digest(row["request_json"]) != row["request_sha256"] or
                    digest(row["event_json"]) != row["event_sha256"]):
                raise ValueError("History checksum mismatch.")
            request = TaskUpdateRequest.model_validate_json(row["request_json"])
            revision = state["revision"] + 1
            previous_hash = history[-1]["event_sha256"]
            if (row["revision"] != revision or request.expected_revision != state["revision"] or
                    row["previous_event_sha256"] != previous_hash):
                raise ValueError("History sequence mismatch.")
            expected = make_event(task["task_id"], revision, state["status"], request,
                                  row["created_at"], previous_hash)
            if json.loads(row["event_json"]) != expected:
                raise ValueError("History event differs from its recorded update.")
            history.append(expected | {"event_sha256": row["event_sha256"]})
            state.update(status=expected["to_status"], revision=revision,
                         status_label=STATUS_LABELS[expected["to_status"]], updated_at=row["created_at"])
            if request.note is not None:
                state["latest_note"] = request.note
        except (ValueError, KeyError, TypeError) as error:
            raise InvestigationIntegrityError("Stored task history is invalid.") from error
    return state, history


class TaskProgressStore:
    """Serialize updates, enforce legal transitions, and replay identical writes."""
    def __init__(self, library):
        from backend.investigations.task_approval import TaskApprovalStore
        self.library = library
        self.approvals = TaskApprovalStore(library)

    def initialize(self):
        self.approvals.initialize()
        with closing(self.library.connect()) as c, c:
            c.execute("BEGIN IMMEDIATE")
            for statement in SCHEMA.split(";"):
                if statement.strip():
                    c.execute(statement)

    def _task(self, c, task_id):
        row = c.execute("SELECT proposal_id FROM rw_tasks WHERE task_id=?", (task_id,)).fetchone()
        if row is None:
            raise LookupError("Approved task not found.")
        gate = self.approvals._decode(c, self.approvals._proposal_row(c, row["proposal_id"]))
        return {**gate["task"], **{key: gate[key] for key in
                ("proposal_id", "investigation_id", "evidence_review_id", "dataset_id", "product_pk", "batch_id")},
                "persisted": True}

    def history(self, task_id):
        with closing(self.library.connect()) as c:
            c.execute("BEGIN")
            task = self._task(c, task_id)
            _, history = read_progress(c, task)
            return {"task_id": task_id, "task": task, "history": history,
                    "history_count": len(history), "persisted": True,
                    "history_basis": "saved_approval_creation_and_persisted_task_updates"}

    def update(self, task_id, key, request):
        request_json = canonical(request.model_dump())
        with closing(self.library.connect()) as c, c:
            c.execute("BEGIN IMMEDIATE")
            task = self._task(c, task_id)
            _, history = read_progress(c, task)
            existing = c.execute("SELECT * FROM rw_task_updates WHERE task_id=? AND idempotency_key=?",
                                 (task_id, key)).fetchone()
            if existing:
                if existing["request_json"] != request_json:
                    raise InvestigationConflict("Update Idempotency-Key was already used for different content.")
                event = next(event for event in history if event["revision"] == existing["revision"])
                return {"task": task, "event": event, "persisted": True}, False
            if request.expected_revision != task["revision"]:
                raise InvestigationConflict("Task revision changed; read the task and review your update again.")
            timestamp = datetime.now(timezone.utc).isoformat()
            event = make_event(task_id, task["revision"] + 1, task["status"], request,
                               timestamp, history[-1]["event_sha256"])
            event_json = canonical(event)
            c.execute("""INSERT INTO rw_task_updates(task_id,revision,idempotency_key,request_json,
                request_sha256,event_json,event_sha256,previous_event_sha256,created_at)
                VALUES (?,?,?,?,?,?,?,?,?)""", (task_id, event["revision"], key, request_json,
                digest(request_json), event_json, digest(event_json), event["previous_event_sha256"], timestamp))
            # Return state from the same validation path used by all later reads.
            updated = self._task(c, task_id)
            return {"task": updated, "event": event | {"event_sha256": digest(event_json)}, "persisted": True}, True
