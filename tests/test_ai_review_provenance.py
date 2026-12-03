"""Optional AI assistance, immutable provenance and unchanged approval boundary."""
from contextlib import closing
from copy import deepcopy
from pathlib import Path
import tempfile
import unittest

from backend.library.scoped_store import ScopedProductLibrary, stable_id
from backend.investigations.scoped_workflow import ScopedInvestigationRequest
from backend.investigations.persistence import create_saved_investigation, InvestigationIntegrityError
from backend.investigations.evidence_report import EvidenceReportStore, EvidenceReviewRequest
from backend.investigations.ai_provenance import DraftArchive


class AIProvenanceTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory(); self.addCleanup(tmp.cleanup)
        self.library = ScopedProductLibrary(Path(tmp.name) / 'app.sqlite3')
        self.library.initialize()
        self.library.import_batch('D', 'B', 'test',
            [{'parent_asin':'PRODUCT','category':'test'}],
            [{'review_id':'R1','parent_asin':'PRODUCT','review_text':'The pump is easy to use.',
              'rating':5,'helpful_vote':0,'verified_purchase':0,'source_dataset':'test','source_row':0}])
        request = ScopedInvestigationRequest(dataset_id='D',batch_id='B',
            product_pk=stable_id('P-','D','PRODUCT'),question='pump')
        self.record, _ = create_saved_investigation(self.library,request,'create')
        self.iid=self.record['investigation_id']
        self.store=EvidenceReportStore(self.library);self.store.initialize()
        self.archive=DraftArchive(self.library)
        self.payload={'assessments':[{'review_pk':self.record['result']['evidence'][0]['review_pk'],
                       'relevance':'relevant','excerpt':'The pump is easy to use.','note':'Easy operation.',
                       'experience':'favorable'}], 'sufficiency':'sufficient','rationale':'A scoped example.',
                      'answer':'One sampled reviewer describes an easy-to-use pump.'}
        self.draft={'model':'gemini-test','findings':[{'review_id':'R1','excerpt':'The pump is easy to use.',
                    'statement':'Easy operation.'}], 'final_answer':'Original AI answer'}

    def submit(self, usage=None, key='submit'):
        payload=deepcopy(self.payload)
        if usage is not None: payload['ai_usage']=usage
        return self.store.submit(self.iid,key,EvidenceReviewRequest(**payload))[0]

    def test_manual_submission_needs_no_draft(self):
        report=self.submit({'generated_draft_ids':[],'prefilled_draft_ids':[]})
        self.assertFalse(report['llm_used'])
        self.assertFalse(report['ai_assistance']['draft_generated'])
        self.assertFalse(report['ai_assistance']['prefill_used'])
        self.assertEqual(report['answer']['author'],'human_reviewer')

    def test_generated_only_does_not_imply_prefill(self):
        saved=self.archive.save(self.iid,self.draft)
        report=self.submit({'generated_draft_ids':[saved['draft_id']],'prefilled_draft_ids':[]})
        self.assertTrue(report['llm_used'])
        self.assertFalse(report['ai_assistance']['prefill_used'])
        self.assertEqual(report['answer']['text'],self.payload['answer'])
        self.assertEqual(report['ai_assistance']['drafts'][0]['draft'],self.draft)

    def test_prefilled_report_persists_after_reopening(self):
        saved=self.archive.save(self.iid,self.draft)
        usage={'generated_draft_ids':[saved['draft_id']],'prefilled_draft_ids':[saved['draft_id']]}
        report=self.submit(usage)
        self.assertTrue(report['ai_assistance']['prefill_used'])
        self.assertEqual(report['answer']['author'],'human_reviewer_with_ai_prefill')
        self.assertEqual(EvidenceReportStore(self.library).get_report(self.iid), report)
        self.assertEqual(self.submit(usage)['evidence_review_id'],report['evidence_review_id'])
        self.assertFalse(report['next_step']['task_creation_allowed'])
        self.assertIn('reviewed_at',report)

    def test_outside_or_missing_drafts_rejected(self):
        saved=self.archive.save(self.iid,self.draft)
        with self.assertRaises(ValueError): self.archive.resolve('ANOTHER',{'generated_draft_ids':[saved['draft_id']],'prefilled_draft_ids':[]})
        with self.assertRaises(ValueError): self.submit({'generated_draft_ids':[],'prefilled_draft_ids':[saved['draft_id']]})

    def test_archive_tampering_detected(self):
        saved=self.archive.save(self.iid,self.draft)
        with closing(self.library.connect()) as c,c:
            c.execute('UPDATE rw_ai_review_drafts SET draft_json=? WHERE draft_id=?',('{}',saved['draft_id']))
        with self.assertRaises(InvestigationIntegrityError): self.archive.list(self.iid)

    def test_legacy_review_compatible(self):
        report=self.submit()
        self.assertNotIn('ai_assistance',report)
        self.assertEqual(report,EvidenceReportStore(self.library).get_report(self.iid))

    def test_generating_draft_never_submits_review_or_task(self):
        self.archive.save(self.iid,self.draft)
        report=self.store.get_report(self.iid)
        self.assertEqual(report['assessment_status'],'awaiting_human_review')
        self.assertIsNone(report['answer'])
        self.assertEqual(len(report['available_ai_drafts']),1)
        with closing(self.library.connect()) as c:
            self.assertEqual(c.execute('SELECT COUNT(*) FROM rw_evidence_reviews').fetchone()[0],0)
            tables={r[0] for r in c.execute("SELECT name FROM sqlite_master WHERE type='table'")}
            self.assertNotIn('rw_tasks',tables)

if __name__=='__main__': unittest.main()
