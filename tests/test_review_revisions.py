"""Submitted reports are locked; historical access and retries remain available."""
from copy import deepcopy
import unittest
import test_ai_review_provenance as fixtures
from backend.investigations.evidence_report import EvidenceReviewRequest
from backend.investigations.persistence import InvestigationConflict

class ReadOnlyReviewTests(unittest.TestCase):
    setUp = fixtures.AIProvenanceTests.setUp
    submit = fixtures.AIProvenanceTests.submit

    def test_identical_retry_returns_original(self):
        original=self.submit()
        report,created=self.store.submit(self.iid,'submit',EvidenceReviewRequest(**self.payload))
        self.assertFalse(created)
        self.assertEqual(report,original)

    def test_new_key_cannot_add_review(self):
        original=self.submit()
        with self.assertRaises(InvestigationConflict):
            self.store.submit(self.iid,'another',EvidenceReviewRequest(**self.payload))
        self.assertEqual(self.store.get_report(self.iid),original)
        self.assertEqual(len(self.store.list_reviews(self.iid)['items']),1)

    def test_old_revision_client_rejected(self):
        original=self.submit()
        data=deepcopy(self.payload)
        data.update(base_evidence_review_id=original['evidence_review_id'],
                    revision_note='Attempted revision',answer='Changed answer.')
        with self.assertRaises(InvestigationConflict):
            self.store.submit(self.iid,'revision',EvidenceReviewRequest(**data))
        self.assertEqual(self.store.get_review(self.iid,original['evidence_review_id']),original)

    def test_changed_retry_rejected(self):
        original=self.submit()
        data=deepcopy(self.payload);data['answer']='Changed answer.'
        with self.assertRaises(InvestigationConflict):
            self.store.submit(self.iid,'submit',EvidenceReviewRequest(**data))
        self.assertEqual(self.store.get_report(self.iid),original)
