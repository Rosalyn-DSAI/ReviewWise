"""Test-only fixture for historical databases that already contain revisions.""" 
from contextlib import closing
from datetime import datetime, timezone
from uuid import uuid4
from backend.investigations.evidence_report import EvidenceReportStore, build_report, canonical, digest

def seed_legacy_review(library, investigation_id, payload, key):
    store=EvidenceReportStore(library)
    record=store.investigations.get(investigation_id)
    report=build_report(record,payload)
    text=canonical(report)
    eid='ER-'+uuid4().hex
    with closing(library.connect()) as c,c:
        c.execute("""INSERT INTO rw_evidence_reviews
        (evidence_review_id,investigation_id,idempotency_key,assessment_json,report_json,
         report_sha256,investigation_result_sha256,created_at)
        VALUES (?,?,?,?,?,?,?,?)""",
        (eid,investigation_id,key,canonical(payload),text,digest(text),
         digest(canonical(record['result'])),datetime.now(timezone.utc).isoformat(timespec='microseconds')))
    return store.get_review(investigation_id,eid)
