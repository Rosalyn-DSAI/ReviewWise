"""Human evidence assessment and deterministic local LangGraph report assembly."""
from contextlib import closing
from datetime import datetime, timezone
import json
from typing import Annotated, Literal, TypedDict
import uuid

from langgraph.graph import START, END, StateGraph
from pydantic import BaseModel, ConfigDict, Field, StringConstraints

from backend.investigations.persistence import (
    InvestigationStore, InvestigationConflict, InvestigationIntegrityError, canonical, digest,
)

Text = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=2000)]


class EvidenceAssessment(BaseModel):
    model_config = ConfigDict(extra="forbid")
    review_pk: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=200)]
    relevance: Literal["relevant", "irrelevant", "uncertain"]
    # Do not strip quotes: exact source text, including whitespace, is significant.
    excerpt: Annotated[str, StringConstraints(min_length=1, max_length=20000)] | None = None
    note: Text
    experience: Literal["favorable", "unfavorable", "mixed", "neutral", "not_assessed"] = "not_assessed"


class AIReviewUsage(BaseModel):
    model_config = ConfigDict(extra="forbid")
    generated_draft_ids: list[Annotated[str, StringConstraints(min_length=1, max_length=100)]] = Field(default_factory=list, max_length=100)
    prefilled_draft_ids: list[Annotated[str, StringConstraints(min_length=1, max_length=100)]] = Field(default_factory=list, max_length=100)


class EvidenceReviewRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    base_evidence_review_id: Annotated[str, StringConstraints(min_length=1, max_length=200)] | None = None
    revision_note: Text | None = None
    ai_usage: AIReviewUsage | None = None
    assessments: list[EvidenceAssessment] = Field(max_length=20)
    sufficiency: Literal["sufficient", "insufficient", "uncertain"]
    rationale: Text
    answer: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=4000)] | None = None


class ReportState(TypedDict, total=False):
    investigation: dict
    review: dict
    assessments: list[dict]
    report: dict
    trace: list[str]


def build_report(investigation, review=None, ai_context=None):
    """Check IDs/quotes, preserve human judgments and assemble a scoped report."""
    def validate(state):
        saved = state["investigation"]["result"]
        evidence = saved["evidence"]
        assessment = state.get("review")
        if assessment is None:
            return {"assessments": [], "trace": ["validate_report_evidence"]}
        request = EvidenceReviewRequest.model_validate(assessment)
        items = {e["review_pk"]: e for e in evidence}
        ids = [a.review_pk for a in request.assessments]
        if len(ids) != len(set(ids)) or set(ids) != set(items):
            raise ValueError("Assess every returned review exactly once; do not add outside evidence.")
        for a in request.assessments:
            if a.relevance == "relevant" and (a.excerpt is None or not a.excerpt.strip()):
                raise ValueError("Relevant evidence requires an exact nonblank source excerpt.")
            if a.excerpt is not None and (not a.excerpt.strip() or a.excerpt not in items[a.review_pk]["review_text"]):
                raise ValueError("Excerpt must occur verbatim in the saved review text.")
            if a.relevance != "relevant" and a.experience != "not_assessed":
                raise ValueError("Experience labels apply only to evidence marked relevant.")
        relevant = [a for a in request.assessments if a.relevance == "relevant"]
        if request.sufficiency == "sufficient" and (not relevant or request.answer is None):
            raise ValueError("Sufficient evidence requires a relevant cited review and a human-written answer.")
        if request.sufficiency != "sufficient" and request.answer is not None:
            raise ValueError("A final answer is allowed only when the reviewer marks evidence sufficient.")
        # Keep retrieval order rather than the order supplied by the reviewer.
        by_id = {a.review_pk: a.model_dump() for a in request.assessments}
        return {"review": request.model_dump(), "assessments": [by_id[e["review_pk"]] for e in evidence],
                "trace": ["validate_report_evidence"]}

    def assess(state):
        return {"trace": state["trace"]+["record_human_evidence_assessment"]}

    def await_review(state):
        return {"trace": state["trace"]+["require_human_evidence_review"]}

    def assemble(state):
        record, review = state["investigation"], state.get("review")
        saved = record["result"]
        labels = {a["review_pk"]: a for a in state["assessments"]}
        evidence = []
        for rank, item in enumerate(saved["evidence"], 1):
            evidence.append({**item, "retrieval_rank": rank,
                             "human_assessment": labels.get(item["review_pk"])})
        counts = {label: sum(a["relevance"] == label for a in state["assessments"])
                  for label in ("relevant", "irrelevant", "uncertain")}
        experiences = {label: sum(a["relevance"] == "relevant" and a["experience"] == label
                                 for a in state["assessments"])
                       for label in ("favorable", "unfavorable", "mixed", "neutral", "not_assessed")}
        differing = bool(experiences["mixed"] or (experiences["favorable"] and experiences["unfavorable"]))
        report = {
            "investigation_id": record["investigation_id"],
            **{k: record[k] for k in ("dataset_id", "product_pk", "batch_id")},
            "parent_asin": saved["parent_asin"], "source_dataset": saved["source_dataset"],
            "question": record["request"]["question"],
            "report_version": "human-reviewed-extractive-report-v1",
            "report_type": "deterministic_evidence_report", "llm_used": False,
            "assessment_status": "human_reviewed" if review else "awaiting_human_review",
            "evidence_sufficiency": {"status": review["sufficiency"] if review else "not_assessed",
                                     "assessed_by": "human_reviewer" if review else None,
                                     "rationale": review["rationale"] if review else None,
                                     "scope": "returned_evidence_only"},
            "answer": ({"text": review["answer"], "author": "human_reviewer",
                        "citation_review_pks": [a["review_pk"] for a in state["assessments"]
                                                 if a["relevance"] == "relevant"]}
                       if review and review["sufficiency"] == "sufficient" else None),
            "summary": ("Human-reviewed source examples and a reviewer-written answer are provided."
                        if review and review["sufficiency"] == "sufficient" else
                        "The reviewer did not establish sufficient evidence for an answer."
                        if review else "Keyword examples require human relevance and sufficiency review."),
            "statistics": {"retrieval": saved["statistics"],
                           "human_review": {"assessed_reviews": len(state["assessments"]),
                                            "denominator": len(saved["evidence"]),
                                            "count_basis": "returned_reviews_not_product_population", **counts}},
            "experience_comparison": {"basis": "human_labels_on_relevant_returned_reviews",
                                      "counts": experiences,
                                      "differing_experience_labels": differing if review else None,
                                      "interpretation": "Different experience labels are not verified logical contradictions or defects."},
            "evidence": evidence, "sentiment": saved["sentiment"],
            "retrieval_attempts": saved["retrieval_attempts"],
            "investigation_trace": saved["trace"],
            "report_trace": state["trace"]+["assemble_structured_report"],
            "limitations": [
                "Relevance, experience labels, sufficiency and answer text are supplied by a human, not inferred automatically.",
                "Only the returned source examples were assessed; relevant reviews may have been missed or excluded by limit.",
                "Source excerpt containment and scope are checked; semantic support and factual truth are not automatically verified.",
                "Counts are not complaint prevalence, verified defects, causal findings or full Amazon history.",
                "This report is not task approval. No business task is created. No reviewer authentication is implemented.",
                "The report refers to the saved investigation snapshot, not a fresh scan of live source data."
            ]}
        if review is not None and review.get("ai_usage") is not None:
            usage = review["ai_usage"]
            if ai_context is None:
                raise ValueError("AI provenance must be resolved by the server.")
            if [d["draft_id"] for d in ai_context] != usage["generated_draft_ids"]:
                raise ValueError("AI provenance does not match the review.")
            applied = bool(usage["prefilled_draft_ids"])
            report.update(report_version="human-reviewed-extractive-report-v2",
                          llm_used=bool(ai_context),
                          ai_assistance={**usage, "draft_generated": bool(ai_context),
                                         "prefill_used": applied, "drafts": ai_context,
                                         "usage_basis": "prefill_action_reported_by_frontend",
                                         "human_confirmation_required": True})
            if report["answer"]:
                report["answer"]["author"] = ("human_reviewer_with_ai_prefill" if applied else "human_reviewer")
            report["summary"] = ("Human-confirmed review and final answer; see the AI assistance record for draft usage."
                                 if review["sufficiency"] == "sufficient" else report["summary"])
            report["limitations"][0] = ("A human submitted the final judgments. Optional AI drafts and reported prefill usage "
                                         "are recorded separately; manual copying and edits are not automatically inferred.")
        if review is not None and review.get("base_evidence_review_id"):
            report["revision"] = {"revises_evidence_review_id": review["base_evidence_review_id"],
                                  "note": review.get("revision_note")}
        return {"report": report}

    graph = StateGraph(ReportState)
    graph.add_node("validate_report_evidence", validate)
    graph.add_node("record_human_evidence_assessment", assess)
    graph.add_node("require_human_evidence_review", await_review)
    graph.add_node("assemble_structured_report", assemble)
    graph.add_edge(START, "validate_report_evidence")
    graph.add_conditional_edges("validate_report_evidence",
        lambda s: "reviewed" if s.get("review") is not None else "pending",
        {"reviewed":"record_human_evidence_assessment", "pending":"require_human_evidence_review"})
    graph.add_edge("record_human_evidence_assessment", "assemble_structured_report")
    graph.add_edge("require_human_evidence_review", "assemble_structured_report")
    graph.add_edge("assemble_structured_report", END)
    return graph.compile().invoke({"investigation": investigation, "review": review},
                                   {"recursion_limit": 8})["report"]



def with_next_step(report):
    """Derive an explicit local graph decision without rewriting saved snapshots.

    This is response guidance, not task authorization or an interrupt/checkpointer.
    The human assessment remains the source of the semantic judgment.
    """
    class DecisionState(TypedDict, total=False):
        report: dict
        trace: list[str]
        next_step: dict

    def evaluate(state):
        return {"trace": ["evaluate_evidence_review"]}

    def choose(state):
        value = state["report"]
        if value["assessment_status"] != "human_reviewed":
            return "review"
        status = value["evidence_sufficiency"]["status"]
        if status == "uncertain":
            return "clarify"
        if status != "sufficient" or value["answer"] is None:
            return "stop"
        return "ready"

    def decision(action, reason, clarification=None, answer_allowed=False):
        def apply(state):
            value = state["report"]
            return {"next_step": {
                "policy_version": "human-evidence-next-step-v1",
                "action": action, "reason": reason,
                "decision_basis": "human_review" if value["assessment_status"] == "human_reviewed" else "review_missing",
                "reviewer_rationale": value["evidence_sufficiency"]["rationale"],
                "clarification_question": clarification(value) if clarification else None,
                "answer_allowed": answer_allowed, "task_creation_allowed": False,
                "scope": "returned_evidence_only",
                "trace": state["trace"]+[action]}}
        return apply

    graph = StateGraph(DecisionState)
    graph.add_node("evaluate_evidence_review", evaluate)
    graph.add_node("request_human_evidence_review", decision(
        "request_human_evidence_review", "No human relevance or sufficiency assessment has been recorded."))
    graph.add_node("request_clarification", decision(
        "request_clarification", "The reviewer marked the returned evidence uncertain; no final answer is provided.",
        lambda value: "For the question '"+value["question"]+
                      "', which specific product aspect or outcome should be investigated, and what additional evidence is needed?"))
    graph.add_node("abstain", decision(
        "abstain", "The reviewer did not establish sufficient returned evidence; stop without a supported final answer.",
        lambda value: "For the question '"+value["question"]+
                      "', can you provide a narrower question or additional source evidence for the same product?"))
    graph.add_node("report_available", decision(
        "report_available", "A human-written answer is available within the reviewed sample scope; this does not authorize a business task.",
        answer_allowed=True))
    graph.add_edge(START, "evaluate_evidence_review")
    graph.add_conditional_edges("evaluate_evidence_review", choose,
        {"review": "request_human_evidence_review", "clarify": "request_clarification",
         "stop": "abstain", "ready": "report_available"})
    for name in ("request_human_evidence_review", "request_clarification", "abstain", "report_available"):
        graph.add_edge(name, END)
    result = graph.compile().invoke({"report": report}, {"recursion_limit": 6})
    return {**report, "next_step": result["next_step"]}


SCHEMA = """
CREATE TABLE IF NOT EXISTS rw_evidence_reviews (
    review_number INTEGER PRIMARY KEY AUTOINCREMENT,
    evidence_review_id TEXT NOT NULL UNIQUE,
    investigation_id TEXT NOT NULL REFERENCES rw_investigations(investigation_id),
    idempotency_key TEXT NOT NULL,
    assessment_json TEXT NOT NULL,
    report_json TEXT NOT NULL,
    report_sha256 TEXT NOT NULL,
    investigation_result_sha256 TEXT NOT NULL,
    created_at TEXT NOT NULL,
    UNIQUE(investigation_id,idempotency_key)
);
CREATE INDEX IF NOT EXISTS rw_evidence_review_investigation
    ON rw_evidence_reviews(investigation_id,review_number);
"""


class EvidenceReportStore:
    def __init__(self, library):
        self.library = library
        self.investigations = InvestigationStore(library)

    def initialize(self):
        self.investigations.initialize()
        with closing(self.library.connect()) as c, c:
            c.execute("BEGIN IMMEDIATE")
            for statement in SCHEMA.split(";"):
                if statement.strip(): c.execute(statement)
        from backend.investigations.ai_provenance import DraftArchive
        DraftArchive(self.library).initialize()

    def _decode(self, row, record):
        if (digest(row["report_json"]) != row["report_sha256"] or
                digest(canonical(record["result"])) != row["investigation_result_sha256"]):
            raise InvestigationIntegrityError("Evidence review snapshot integrity mismatch.")
        try:
            report = json.loads(row["report_json"])
            assessment = json.loads(row["assessment_json"])
            from backend.investigations.ai_provenance import DraftArchive
            context = DraftArchive(self.library).resolve(record["investigation_id"], assessment.get("ai_usage"))
            if report != build_report(record, assessment, context):
                raise InvestigationIntegrityError("Evidence review differs from its recorded assessment.")
        except (ValueError, KeyError, TypeError) as error:
            raise InvestigationIntegrityError("Stored evidence review is invalid.") from error
        return with_next_step({**report, "evidence_review_id": row["evidence_review_id"],
                "review_number": row["review_number"], "reviewed_at": row["created_at"],
                "review_persisted": True})

    def get_report(self, investigation_id):
        record = self.investigations.get(investigation_id)
        with closing(self.library.connect()) as c:
            row = c.execute("SELECT * FROM rw_evidence_reviews WHERE investigation_id=? ORDER BY review_number DESC LIMIT 1",
                            (investigation_id,)).fetchone()
        if row: return self._decode(row, record)
        from backend.investigations.ai_provenance import DraftArchive
        return with_next_step(build_report(record) | {"evidence_review_id": None, "review_persisted": False,
                              "available_ai_drafts": DraftArchive(self.library).list(investigation_id)})

    def list_reviews(self, investigation_id):
        record = self.investigations.get(investigation_id)
        with closing(self.library.connect()) as c:
            rows = c.execute("SELECT * FROM rw_evidence_reviews WHERE investigation_id=? "
                             "ORDER BY review_number DESC", (investigation_id,)).fetchall()
        items = []
        for index, row in enumerate(rows):
            report = self._decode(row, record)
            items.append({"evidence_review_id": report["evidence_review_id"],
                          "review_number": report["review_number"], "reviewed_at": report["reviewed_at"],
                          "sufficiency": report["evidence_sufficiency"]["status"],
                          "revision": report.get("revision"), "is_latest": index == 0})
        return {"investigation_id": investigation_id, "items": items}

    def get_review(self, investigation_id, evidence_review_id):
        record = self.investigations.get(investigation_id)
        with closing(self.library.connect()) as c:
            row = c.execute("SELECT * FROM rw_evidence_reviews WHERE investigation_id=? AND evidence_review_id=?",
                            (investigation_id, evidence_review_id)).fetchone()
        if row is None:
            raise LookupError("Evidence review not found in this investigation.")
        return self._decode(row, record)

    def submit(self, investigation_id, key, request):
        record = self.investigations.get(investigation_id)
        assessment_data = request.model_dump()
        if request.ai_usage is None:
            assessment_data.pop("ai_usage", None)  # Preserve replay identity of legacy requests.
        for optional_field in ("base_evidence_review_id", "revision_note"):
            if assessment_data.get(optional_field) is None:
                assessment_data.pop(optional_field, None)
        if request.revision_note and not request.base_evidence_review_id:
            raise ValueError("A revision note requires a base evidence review.")
        assessment_json = canonical(assessment_data)
        # Do not allow labels/quotes to turn into instructions or create tasks.
        from backend.investigations.ai_provenance import DraftArchive
        context = DraftArchive(self.library).resolve(
            investigation_id, request.ai_usage.model_dump() if request.ai_usage else None)
        report = build_report(record, assessment_data, context)
        with closing(self.library.connect()) as c, c:
            c.execute("BEGIN IMMEDIATE")
            inv = c.execute("SELECT * FROM rw_investigations WHERE investigation_id=?", (investigation_id,)).fetchone()
            if inv is None: raise LookupError("Investigation not found.")
            current = self.investigations._decode(c, inv)
            if current != record:
                raise InvestigationConflict("Investigation changed during evidence review.")
            row = c.execute("SELECT * FROM rw_evidence_reviews WHERE investigation_id=? AND idempotency_key=?",
                            (investigation_id, key)).fetchone()
            if row:
                if row["assessment_json"] != assessment_json:
                    raise InvestigationConflict("Review Idempotency-Key was already used for a different assessment.")
                return self._decode(row, record), False
            # Keep identical retries above, but never accept another assessment.
            if c.execute("SELECT 1 FROM rw_evidence_reviews WHERE investigation_id=? LIMIT 1",
                         (investigation_id,)).fetchone():
                raise InvestigationConflict("This investigation already has a saved evidence review. Submitted reports are read-only.")
            if request.base_evidence_review_id or request.revision_note:
                raise InvestigationConflict("Evidence review revisions are disabled.")
            eid = "ER-"+uuid.uuid4().hex
            text = canonical(report)
            c.execute("""INSERT INTO rw_evidence_reviews(evidence_review_id,investigation_id,
                idempotency_key,assessment_json,report_json,report_sha256,investigation_result_sha256,created_at)
                VALUES (?,?,?,?,?,?,?,?)""", (eid,investigation_id,key,assessment_json,text,digest(text),
                digest(canonical(record["result"])),datetime.now(timezone.utc).isoformat(timespec="microseconds")))
            row = c.execute("SELECT * FROM rw_evidence_reviews WHERE evidence_review_id=?", (eid,)).fetchone()
            return self._decode(row, record), True
