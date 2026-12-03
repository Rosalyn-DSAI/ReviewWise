"""Atomic immutable investigation snapshots, distinct from approved business tasks."""
from contextlib import closing
from copy import deepcopy
from datetime import datetime, timezone
import hashlib
import json
import sqlite3
import uuid

from backend.library.scoped_store import bundle_hash
from backend.library.retrieval import keywords_for, rank_reviews
from backend.investigations.workflow import retry_query


class InvestigationConflict(ValueError):
    """An idempotency identity or source snapshot conflicts with the request."""


class InvestigationIntegrityError(RuntimeError):
    """Stored or generated evidence does not satisfy the snapshot contract."""


SCHEMA = """
CREATE UNIQUE INDEX IF NOT EXISTS rw_review_owned_identity
    ON rw_reviews(review_pk,dataset_id,product_pk,batch_id);
CREATE TABLE IF NOT EXISTS rw_investigations (
    investigation_id TEXT PRIMARY KEY,
    idempotency_key TEXT NOT NULL UNIQUE,
    request_json TEXT NOT NULL,
    request_sha256 TEXT NOT NULL,
    result_json TEXT NOT NULL,
    result_sha256 TEXT NOT NULL,
    dataset_id TEXT NOT NULL,
    product_pk TEXT NOT NULL,
    batch_id TEXT NOT NULL,
    batch_content_sha256 TEXT NOT NULL,
    status TEXT NOT NULL CHECK(status IN ('keyword_evidence_found','insufficient_evidence')),
    workflow_version TEXT NOT NULL,
    created_at TEXT NOT NULL,
    UNIQUE(investigation_id,dataset_id,product_pk,batch_id),
    FOREIGN KEY(batch_id,dataset_id,product_pk)
        REFERENCES rw_batch_products(batch_id,dataset_id,product_pk)
);
CREATE TABLE IF NOT EXISTS rw_investigation_evidence (
    investigation_id TEXT NOT NULL,
    evidence_rank INTEGER NOT NULL CHECK(evidence_rank >= 1),
    review_pk TEXT NOT NULL,
    dataset_id TEXT NOT NULL,
    product_pk TEXT NOT NULL,
    batch_id TEXT NOT NULL,
    PRIMARY KEY(investigation_id,evidence_rank),
    UNIQUE(investigation_id,review_pk),
    FOREIGN KEY(investigation_id,dataset_id,product_pk,batch_id)
        REFERENCES rw_investigations(investigation_id,dataset_id,product_pk,batch_id),
    FOREIGN KEY(review_pk,dataset_id,product_pk,batch_id)
        REFERENCES rw_reviews(review_pk,dataset_id,product_pk,batch_id)
);
CREATE INDEX IF NOT EXISTS rw_investigation_scope
    ON rw_investigations(dataset_id,product_pk,batch_id,created_at);
"""


def canonical(value):
    return json.dumps(value, sort_keys=True, ensure_ascii=False, separators=(",", ":"), allow_nan=False)


def digest(text):
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


class InvestigationStore:
    """Use the same SQLite file and scope ownership as the scoped library."""
    def __init__(self, library):
        self.library = library

    def initialize(self):
        # Scoped tables must exist; never copy or migrate legacy rows here.
        with closing(self.library.connect()) as c, c:
            c.execute("BEGIN IMMEDIATE")
            for statement in SCHEMA.split(";"):
                if statement.strip():
                    c.execute(statement)

    def _decode(self, c, row):
        try:
            if digest(row["request_json"]) != row["request_sha256"] or digest(row["result_json"]) != row["result_sha256"]:
                raise InvestigationIntegrityError("Stored investigation snapshot failed integrity checks.")
            request, result = json.loads(row["request_json"]), json.loads(row["result_json"])
            scope = {k: row[k] for k in ("dataset_id", "product_pk", "batch_id")}
            if any(request.get(k) != v or result.get(k) != v for k, v in scope.items()):
                raise InvestigationIntegrityError("Stored investigation scope mismatch.")
            if (result.get("investigation_id") != row["investigation_id"] or result.get("persisted") is not True or
                    result.get("status") != row["status"] or result.get("workflow_version") != row["workflow_version"]):
                raise InvestigationIntegrityError("Stored investigation metadata mismatch.")
            links = c.execute(
                "SELECT * FROM rw_investigation_evidence WHERE investigation_id=? ORDER BY evidence_rank",
                (row["investigation_id"],)).fetchall()
            evidence = result["evidence"]
            if len(links) != len(evidence):
                raise InvestigationIntegrityError("Stored evidence link count mismatch.")
            for rank, (link, item) in enumerate(zip(links, evidence), 1):
                if (link["evidence_rank"] != rank or link["review_pk"] != item["review_pk"] or
                        any(item.get(k) != v or link[k] != v for k, v in scope.items())):
                    raise InvestigationIntegrityError("Stored evidence identity mismatch.")
        except (KeyError, TypeError, json.JSONDecodeError) as error:
            raise InvestigationIntegrityError("Stored investigation snapshot is invalid.") from error
        return {"investigation_id": row["investigation_id"], "created_at": row["created_at"],
                **scope, "persisted": True, "record_type": "saved_evidence_preview",
                "status": row["status"], "batch_content_sha256": row["batch_content_sha256"],
                "request": request, "result": result}

    def _by_key(self, c, key, request_json):
        row = c.execute("SELECT * FROM rw_investigations WHERE idempotency_key=?", (key,)).fetchone()
        if row is None:
            return None
        # Compare full normalized input, not merely the key or a hash collision.
        if row["request_json"] != request_json:
            raise InvestigationConflict("Idempotency-Key was already used for a different request.")
        return self._decode(c, row)

    def replay(self, key, request):
        with closing(self.library.connect()) as c:
            return self._by_key(c, key, canonical(request.model_dump()))

    def get(self, investigation_id):
        with closing(self.library.connect()) as c:
            row = c.execute("SELECT * FROM rw_investigations WHERE investigation_id=?", (investigation_id,)).fetchone()
            if row is None:
                raise LookupError("Investigation not found.")
            # Read the saved snapshot without rerunning retrieval or inference.
            return self._decode(c, row)

    def save(self, key, request, result):
        request_data = request.model_dump()
        request_json = canonical(request_data)
        scope = {k: request_data[k] for k in ("dataset_id", "product_pk", "batch_id")}
        with closing(self.library.connect()) as c, c:
            c.execute("BEGIN IMMEDIATE")
            existing = self._by_key(c, key, request_json)
            if existing is not None:
                return existing, False
            product = self.library._product(c, **scope)
            batch = c.execute("SELECT content_sha256 FROM rw_batches WHERE dataset_id=? AND batch_id=?",
                              (scope["dataset_id"], scope["batch_id"])).fetchone()
            actual_hash = bundle_hash(self.library._export_batch(c, scope["dataset_id"], scope["batch_id"]))
            if actual_hash != batch[0]:
                raise InvestigationConflict("Source batch content changed; no investigation was saved.")
            self._validate_result(c, request_data, result, scope, product)
            investigation_id = "I-" + uuid.uuid4().hex
            saved = deepcopy(result)
            saved["persisted"] = True
            saved["investigation_id"] = investigation_id
            saved["limitations"][-1] = (
                "An immutable evidence preview is saved. No LLM, formal human approval, "
                "tasks or task history are implemented. Keyword evidence is not a verified finding. "
                "Authentication and tenant authorization are not implemented.")
            result_json = canonical(saved)
            created_at = datetime.now(timezone.utc).isoformat(timespec="microseconds")
            c.execute("""INSERT INTO rw_investigations(investigation_id,idempotency_key,
                request_json,request_sha256,result_json,result_sha256,dataset_id,product_pk,
                batch_id,batch_content_sha256,status,workflow_version,created_at)
                VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?)""",
                (investigation_id,key,request_json,digest(request_json),result_json,digest(result_json),
                 scope["dataset_id"],scope["product_pk"],scope["batch_id"],actual_hash,
                 saved["status"],saved["workflow_version"],created_at))
            for rank, item in enumerate(saved["evidence"], 1):
                c.execute("""INSERT INTO rw_investigation_evidence(investigation_id,evidence_rank,
                    review_pk,dataset_id,product_pk,batch_id) VALUES (?,?,?,?,?,?)""",
                    (investigation_id,rank,item["review_pk"],scope["dataset_id"],scope["product_pk"],scope["batch_id"]))
            row = c.execute("SELECT * FROM rw_investigations WHERE investigation_id=?", (investigation_id,)).fetchone()
            return self._decode(c, row), True

    def _validate_result(self, c, request, result, scope, product):
        """Recheck source-linked evidence within the same transaction as saving."""
        if any(result.get(k) != v for k, v in scope.items()):
            raise InvestigationIntegrityError("Generated investigation scope mismatch.")
        for k in ("question", "limit", "include_sentiment", "allow_retry"):
            if result.get(k) != request[k]:
                raise InvestigationIntegrityError("Generated investigation request mismatch.")
        if (result.get("parent_asin") != product["parent_asin"] or
                result.get("source_dataset") != product["source_dataset"] or
                result.get("workflow_version") != "local-scoped-keyword-preview-v3" or
                result.get("llm_used") is not False or result.get("persisted") is not False):
            raise InvestigationIntegrityError("Generated investigation metadata mismatch.")
        evidence = result.get("evidence")
        if not isinstance(evidence, list) or len(evidence) > request["limit"]:
            raise InvestigationIntegrityError("Invalid evidence count.")
        if len({e.get("review_pk") for e in evidence}) != len(evidence):
            raise InvestigationIntegrityError("Duplicate evidence identities.")
        for item in evidence:
            if any(item.get(k) != v for k, v in scope.items()):
                raise InvestigationIntegrityError("Evidence belongs to another scope.")
            row = c.execute("""SELECT r.*,p.parent_asin FROM rw_reviews r
                JOIN rw_products p USING(product_pk,dataset_id)
                WHERE r.dataset_id=? AND r.product_pk=? AND r.batch_id=? AND r.review_pk=?""",
                (scope["dataset_id"],scope["product_pk"],scope["batch_id"],item.get("review_pk"))).fetchone()
            if row is None or any(item.get(k) != row[k] for k in
                                  ("review_id","review_text","source_dataset","source_row","parent_asin")):
                raise InvestigationIntegrityError("Evidence differs from its stored source record.")
        attempts = result.get("retrieval_attempts", [])
        if not 1 <= len(attempts) <= 2 or result.get("retry_count") != len(attempts)-1:
            raise InvestigationIntegrityError("Invalid retrieval attempt history.")
        rows = self.library._reviews(c, **scope)
        fields = ("review_pk", "review_id", "dataset_id", "product_pk", "batch_id",
                  "parent_asin", "review_text", "source_dataset", "source_row")
        expected_query = request["question"]
        expected_evidence = []
        for number, attempt in enumerate(attempts, 1):
            if any(attempt.get(k) != v for k, v in scope.items()):
                raise InvestigationIntegrityError("Retrieval attempt scope mismatch.")
            if attempt.get("attempt") != number or attempt.get("query") != expected_query:
                raise InvestigationIntegrityError("Retrieval query history mismatch.")
            keywords = keywords_for(expected_query)
            matches = rank_reviews([{k: r[k] for k in fields} for r in rows], keywords)
            expected_evidence = matches[:request["limit"]]
            expected = {"keywords": keywords, "searched_reviews": len(rows),
                        "matched_reviews": len(matches), "returned_reviews": len(expected_evidence)}
            if any(attempt.get(k) != v for k, v in expected.items()):
                raise InvestigationIntegrityError("Recorded retrieval counts or keywords mismatch.")
            if number < len(attempts):
                expected_query = retry_query(keywords)
                if matches or not request["allow_retry"] or not expected_query:
                    raise InvestigationIntegrityError("Recorded retry was not permitted.")
        if evidence != expected_evidence:
            raise InvestigationIntegrityError("Generated ranking differs from scoped source retrieval.")
        expected_statistics = {"basis": "final_query_keyword_matching_in_scoped_local_sample",
                               **{k: v for k, v in expected.items() if k != "keywords"}}
        if (result.get("statistics") != expected_statistics or result.get("keywords") != keywords or
                result.get("retrieval_method") != "exact_token_overlap"):
            raise InvestigationIntegrityError("Generated investigation counts or method mismatch.")
        if result.get("status") != ("keyword_evidence_found" if evidence else "insufficient_evidence"):
            raise InvestigationIntegrityError("Generated evidence status mismatch.")


def create_saved_investigation(library, request, key, model_provider=None):
    from backend.investigations.scoped_workflow import run_scoped_investigation
    store = InvestigationStore(library)
    store.initialize()
    replay = store.replay(key, request)
    if replay is not None:
        return replay, False
    # Run tools outside the write transaction. Save only a fully completed preview.
    result = run_scoped_investigation(library, request, model_provider)
    return store.save(key, request, result)
