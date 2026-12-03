"""Immutable AI drafts, separate from human assessments and task approval."""
from contextlib import closing
from datetime import datetime, timezone
import hashlib
import json
from uuid import uuid4


def encode(value):
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"))


class DraftArchive:
    def __init__(self, library):
        self.library = library

    def initialize(self):
        with closing(self.library.connect()) as c, c:
            c.execute('''CREATE TABLE IF NOT EXISTS rw_ai_review_drafts (
                draft_id TEXT PRIMARY KEY,
                investigation_id TEXT NOT NULL REFERENCES rw_investigations(investigation_id),
                model TEXT NOT NULL,
                generated_at TEXT NOT NULL,
                draft_json TEXT NOT NULL,
                draft_sha256 TEXT NOT NULL
            )''')
            c.execute('CREATE INDEX IF NOT EXISTS rw_ai_drafts_investigation '
                      'ON rw_ai_review_drafts(investigation_id, generated_at)')

    def _decode(self, row):
        raw = row['draft_json']
        if hashlib.sha256(raw.encode()).hexdigest() != row['draft_sha256']:
            from backend.investigations.persistence import InvestigationIntegrityError
            raise InvestigationIntegrityError('AI draft integrity mismatch')
        return {k: row[k] for k in ('draft_id', 'investigation_id', 'model', 'generated_at')} | {
            'draft': json.loads(raw)}

    def save(self, investigation_id, draft):
        raw = encode(draft)
        draft_id = 'AID-' + uuid4().hex
        at = datetime.now(timezone.utc).isoformat(timespec='microseconds')
        with closing(self.library.connect()) as c, c:
            c.execute('INSERT INTO rw_ai_review_drafts VALUES (?,?,?,?,?,?)',
                      (draft_id, investigation_id, draft['model'], at, raw,
                       hashlib.sha256(raw.encode()).hexdigest()))
            row = c.execute('SELECT * FROM rw_ai_review_drafts WHERE draft_id=?', (draft_id,)).fetchone()
            return self._decode(row)

    def list(self, investigation_id):
        with closing(self.library.connect()) as c:
            rows = c.execute('SELECT * FROM rw_ai_review_drafts WHERE investigation_id=? '
                             'ORDER BY generated_at DESC, draft_id DESC LIMIT 100',
                             (investigation_id,)).fetchall()
            return [self._decode(row) for row in rows]

    def resolve(self, investigation_id, usage):
        if usage is None:
            return None
        ids, used = usage['generated_draft_ids'], usage['prefilled_draft_ids']
        if len(ids) != len(set(ids)) or len(used) != len(set(used)) or not set(used).issubset(ids):
            raise ValueError('Prefilled drafts must be unique members of generated draft IDs.')
        drafts = []
        with closing(self.library.connect()) as c:
            for draft_id in ids:
                row = c.execute('SELECT * FROM rw_ai_review_drafts WHERE draft_id=? AND investigation_id=?',
                                (draft_id, investigation_id)).fetchone()
                if row is None:
                    raise ValueError('AI draft does not belong to this investigation.')
                drafts.append(self._decode(row))
        return drafts
