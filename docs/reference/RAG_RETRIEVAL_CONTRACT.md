> Technical reference. For current application setup and configuration, use the [project README](../../README.md).

# ReviewWise RAG Retrieval Contract

## 1. Implementation status

Contract revision: explicit dataset/product/batch baseline.

Two interfaces now coexist:

| Interface | Storage | Purpose |
|---|---|---|
| Legacy `/products/...` and `/investigations/preview` | Original products/reviews | Preserve the existing preloaded-library API |
| Scoped `/datasets/...` and `/investigations/scoped-preview` | Additive rw_* tables | Explicit dataset/product/batch retrieval and analysis |

No automatic redirection, latest-batch selection, or merging between these stores
is performed. Migrated legacy data is a snapshot, not a live mirror. New imports
only enter scoped tables. Use scoped routes for independent datasets or batches.

All retrieval and LangGraph execution remain local inside FastAPI. LLM integration
is deferred. No API key, separate LangGraph server or training is required.
Task approval is implemented separately from retrieval as described below. This is the retrieval component of RAG, not an LLM answer generator.

See `docs/SCOPED_LIBRARY_MIGRATION.md` for installation, dry run, backup, migration,
identity discovery, trusted local JSONL import and compatibility verification.

### Saved investigation extension

`POST /investigations` now saves a completed scoped evidence preview, and
`GET /investigations/{investigation_id}` reads its historical snapshot.
The POST requires an `Idempotency-Key` header: 201 for a new record, 200 for an
identical replay, and 409 for conflicting reuse. The saved result has persisted=true
and an investigation_id. It is an evidence preview, not an approved finding or task.

Both original preview endpoints remain nonpersistent. Storage is after graph
execution; the graph's retry rules and rankings do not change.
See `docs/INVESTIGATION_PERSISTENCE.md` for the complete write/read contract.

### No-LLM human evidence report extension

`GET /investigations/{investigation_id}/report` exposes a structured draft or
latest human-reviewed report. `POST /investigations/{investigation_id}/evidence-review`
records relevance labels, exact source excerpts, an overall human sufficiency
judgment and a human-written answer when sufficient. The same local LangGraph
library validates and assembles reports without a model or external API.

The renderer preserves uncertain/irrelevant evidence and differing experience
labels. It verifies IDs, quote containment, counts and scope, not semantic truth.
The original investigation stays unchanged; evidence-review snapshots are saved
separately. Human evidence review is not business-task approval.
See `docs/HUMAN_EVIDENCE_REPORT.md` for validation, replay and report contracts.

### Persisted task approval extension

A read-only task-suggestion preview can now be saved using
`POST /investigations/{investigation_id}/task-proposals`. This creates an immutable
suggestion bound to a sufficient saved evidence review, then pauses awaiting a
human decision. `GET /task-proposals/{proposal_id}` restores the waiting state.
`POST /task-proposals/{proposal_id}/decision` accepts, confirms edited content or
declines. Decision and task creation commit together, at most once per proposal.
`GET /tasks/{task_id}` reads the approved content and scoped source citations.

This is a SQLite persisted-state gate equivalent, not LangGraph interrupt/resume
with a checkpointer. proposal_id is the stable thread_id. No task is created
before an explicit decision; decline never creates a task. Authentication is not
implemented. See `docs/TASK_APPROVAL.md` for replay, concurrency and stale-review
rules. Earlier preview/report endpoints remain separate from business approval.

### Approved-task progress extension

`POST /tasks/{task_id}/updates` records legal status transitions and/or notes on
approved tasks, with an Idempotency-Key and expected_revision. Internal states
open, in_progress and completed correspond to To Do, In Progress and Completed.
`GET /tasks/{task_id}/history` returns ordered creation/status/note events and the
original task/evidence scope. Current task status is consistent across task reads,
proposal reads and approval replays. Approved content and citations stay fixed.
See `docs/TASK_PROGRESS.md` for transition/replay rules and verification.

## 2. Scoped identities and ownership

Every scoped review search, review browse, product detail, rating summary and
investigation requires:

- `dataset_id`: a distinct dataset identity, independent of a human source label.
- `product_pk`: internal product identity; unique within the system.
- `batch_id`: an explicit immutable imported snapshot.

`parent_asin` is the external product-group identifier. It may repeat across
datasets. Different child `asin` values can belong to the same parent group.
A product_pk is derived from dataset_id and parent_asin and persists across batches
of that dataset. Batch IDs are globally unique. No API defaults to all batches.

`review_id` is the preserved source-review identifier and may repeat across
batches or datasets. `review_pk` is the unambiguous internal evidence identity.
Source rows are zero-based line indices in the original source file, interpreted
with source and batch scope, never as universal IDs.

Database constraints enforce:

- Unique dataset/product association: dataset_id + parent_asin.
- Batch belongs to exactly one dataset.
- Explicit product membership in a dataset/batch.
- Review dataset/product/batch belongs to that membership.
- Review source label agrees with the dataset source label.
- Review ID is unique within a batch.
- Source row is unique within a batch/source.

Foreign keys are enabled on every application connection. Scope filtering and
constraints are integrity controls, not tenant authorization. Private multi-user
uploads and authentication are not implemented.

## 3. Scoped discovery and evidence endpoints

| Method/path | Required scope and behavior |
|---|---|
| GET /datasets | List dataset identities and source labels |
| GET /datasets/{dataset_id}/batches | List batches belonging to that dataset |
| GET /datasets/{dataset_id}/products | Required batch_id; limit 1-100 default 20, offset >=0 |
| GET /datasets/{dataset_id}/products/{product_pk} | Required batch_id; validate full membership |
| GET /datasets/{dataset_id}/products/{product_pk}/reviews | Required batch_id; limit 1-100 default 50, offset >=0; recent order |
| GET /datasets/{dataset_id}/products/{product_pk}/reviews/search | Required batch_id and question; limit 1-20 default 5 |
| GET /datasets/{dataset_id}/products/{product_pk}/summary | Required batch_id; deterministic rating summary |
| GET /datasets/{dataset_id}/products/{product_pk}/reviews/{review_pk} | Required batch_id; reopen the exact scoped source record |

Path identities and batch query strings have 1-200 character API bounds. Lookup
uses exact identities. Questions have 1-500 character bounds and must produce a
usable query term. Whitespace-only, stopword-only or single-letter-only questions
fail validation. Unknown products, datasets, batches or mismatched membership
return 404; invalid request parameters return 422. SQLite operation failures are
mapped to 503 by scoped route operations; dependency initialization failures are
not guaranteed to have this same mapping.

An empty but existing product/batch is valid: search returns empty evidence,
summary count is zero and mean rating is null. Missing scope is not treated as
an empty valid corpus.

## 4. Matching and ranking

Legacy and scoped retrieval share `backend/library/retrieval.py` so the identity
migration does not alter ranking behavior.

Only the matching copy is normalized:

1. Decode HTML entities and replace br tags with spaces.
2. Case-fold and normalize straight/curly apostrophes.
3. Remove attached apostrophe-s suffixes, including contractions.
4. Extract `[a-z]+` tokens.
5. Remove fixed query stopwords and single-letter query terms.
6. Deduplicate and alphabetically sort query keywords.
7. Include a review when at least one keyword matches.
8. Score distinct matched keywords; order by score descending, review_id ascending.
9. Return at most limit items.

Stopwords:

```text
a an the and or of to in on for
is are was were do does did what how
about this that it its with please
customer customers review reviews say says
```

This is OR matching, not an all-query-terms requirement. Repeating a term does not
increase its score. The tokenizer does not expand contractions, perform general
stemming, or connect synonyms. `pump` and `pumps`, or `scent` and `smell`, remain
different tokens. Generic words and ambiguous word senses can produce irrelevant
matches. The HTML handling is not a general sanitizer.

## 5. Scoped search output

Search returns HTTP 200 for a valid scope regardless of matches. The fields are:

- dataset_id, product_pk, batch_id: exact scope.
- parent_asin, source_dataset: stored external product/source labels.
- question: outer whitespace removed.
- method: `exact_token_overlap`.
- score_basis: `number_of_distinct_query_terms_matched`.
- keywords: sorted distinct retained query terms.
- searched_reviews: all reviews in the selected scope examined before ranking.
- matched_reviews: keyword-matching reviews before the return limit.
- returned_reviews: actual evidence count after the limit.
- limit: requested return cap.
- status: `matches_found` or `no_keyword_matches`.
- evidence: ranked evidence objects.
- limitations: interpretation and implementation limitations.

Each evidence object includes review_pk, review_id, dataset_id, product_pk,
batch_id, parent_asin, full stored review_text, source_dataset, source_row,
matched_terms and score. It does not include stars as evidence of relevance.
Original text, HTML/entities and provenance are preserved. These are full review
texts, not sentence-level excerpt extraction. The count is bounded but total
response text size is not separately capped.

```text
0 <= returned_reviews <= matched_reviews <= searched_reviews
returned_reviews <= limit
returned_reviews == len(evidence)
score == len(matched_terms)
```

No-match output has empty evidence and zero matches/returns. It does not prove
that no relevant evidence exists. Matching is not verified relevance, a complaint,
customer intent, or a confirmed product defect. No citations are invented by
retrieval, but citation/source accuracy still requires independent validation.

## 6. Scoped local investigation

POST `/investigations/scoped-preview` accepts:

```json
{
  "dataset_id": "COPY_DATASET_ID",
  "product_pk": "COPY_PRODUCT_PK",
  "batch_id": "COPY_BATCH_ID",
  "question": "pump",
  "limit": 5,
  "include_sentiment": false,
  "allow_retry": true
}
```

Scope IDs and question are stripped of outer whitespace. Limit is a strict integer
1-20; the options are strict booleans. Defaults are 5, false and true. Unknown
fields are forbidden. The caller cannot override parent_asin or source_dataset;
they are resolved from validated membership before graph execution.

The scope adapter calls only scoped retrieval. It verifies dataset/product/batch
on the returned result and evidence. The existing graph additionally checks
parent/source consistency and duplicate review IDs. No fallback to legacy or a
broader dataset is allowed.

Nodes:

```text
validate_scope
retrieve_reviews
retry_retrieval                 (conditional, at most once)
classify_evidence               (conditional)
prepare_evidence_preview        (matches)
report_insufficient_evidence    (no matches)
```

Retry occurs only if the initial evidence list is empty, allow_retry is true,
and a finite word-form expansion changes the query:

```text
pump/pumps, bottle/bottles, box/boxes,
leak/leaks, cap/caps, package/packages
```

The expanded query is the sorted union of original terms and declared variants.
There are at most two searches. Any initial match prevents retry, even when it
is irrelevant or weak. The graph is acyclic with invocation recursion_limit=12.
Retry does not judge semantics or contradictions.

Response fields include the original request and resolved external identifiers,
workflow_version=`local-scoped-keyword-preview-v3`, scope_basis=
`explicit_dataset_product_batch`, report_type=`deterministic_template`,
llm_used=false, persisted=false, status, summary, statistics, retrieval_method,
keywords, evidence, retry_count, retrieval_attempts, trace, decisions, sentiment
and limitations.

Every retrieval attempt includes the same dataset_id/product_pk/batch_id.
Top-level question remains the original question. Keywords and statistics describe
the final search. Never add review populations or matches from both attempts.
The statistics basis remains `final_query_keyword_matching_in_scoped_local_sample`.

`keyword_evidence_found` means examples matched keywords. `insufficient_evidence`
means no matches under the recorded queries. Neither status is an automatic
semantic sufficiency or contradiction judgment. Summaries and decisions are fixed
templates, not reasoning generated by an LLM.

## 7. Optional classifier and deterministic statistics

The saved sentiment model is loaded lazily only if requested and evidence exists.
Only returned review_text is passed as model input; rating/helpful metadata is
not predictive input. Per-review ValueError results are skipped and recorded.
Unexpected model failures or invalid/mixed model-version output produce 503.

Sentiment scope is returned_evidence_only. Valid labels are integer 0 and 1.
Positive + negative counts equal successfully processed predictions, which is the
count_denominator. Each prediction carries scoped identity and review_pk.
Statuses are completed, no_eligible_reviews, not_requested or not_run_no_evidence.

The summary endpoint computes rating counts and mean over exactly the requested
scope. It does not use model predictions. Retrieval counts and sentiment counts
are deterministic Python/SQL results, not issue prevalence or full-Amazon counts.
No calibrated confidence or held-out model evaluation is established here.

## 8. Legacy compatibility boundary

The original search endpoint remains:

```text
GET /products/{parent_asin}/reviews/search
```

It requires exact source_dataset and question; limit defaults to 5 and is 1-20.
Path parent_asin is 3-30 characters, source is 1-200, question is 1-500.
It searches only original tables filtered by parent_asin AND source_dataset.
It uses the shared matching rules and its existing output/error shapes.
Its evidence does not gain dataset_id, product_pk, batch_id or review_pk.

The original `/investigations/preview` still uses
`local-keyword-preview-v2` and the original request schema. Its statement that
multi-import identity is not implemented refers to that legacy interface.
It never sees rows imported only into rw_* tables.

The legacy routes must not be presented as supporting multi-dataset isolation.
A migration does not silently change old clients to use a new schema. Frontend
integration must explicitly adopt the new identities and endpoints.

## 9. Writes and trust boundary

Database schema initialization may create additive tables but never silently
copies legacy records. Migration is an explicit CLI with dry-run default and a
consistent SQLite backup before apply. Finished batch content is immutable through
the import API; conflicting reuse fails rather than overwriting evidence.
The local JSONL importer is for trusted administrator input, not user uploads.

Review content is untrusted data. Retrieval does not execute its instructions or
send external messages. No LLM application call occurs. This does not establish
prompt-injection resistance for a future LLM integration.

The preview graph itself does not persist investigations, checkpoints, approval
decisions, tasks or audit histories. Its persisted=false remains accurate. The
separate saved-investigation POST stores a completed preview with persisted=true.
The separate saved-proposal endpoints implement the accept/confirmed-edit/decline
gate; neither evidence-preview interface creates tasks.

## 10. Validation evidence and remaining work

Historical scope-patch validation: the prior full suite had 60 passing tests reported by the user. This patch adds
32 temporary-database migration/isolation tests. The developer ran 88 tests using
real SQLite, FastAPI and LangGraph with only the unrelated ML class import stubbed.
Four original PyTorch sentiment-service tests were not run in that environment;
the full expected local suite is 92. No model accuracy claim follows from these tests.

On a temporary copy of the uploaded database, 20 products and 338 reviews migrated
successfully with legacy rows unchanged. Repeat preflight was idempotent. The
three recorded tokenization-fixed query rankings were identical through legacy
and scoped retrieval. Historical evaluation files retain their original endpoints
and scope labels; this compatibility check is not a new quality improvement.

Existing exploratory post-fix quality results:

| Query | Precision@5 | Recall@5 |
|---|---:|---:|
| Pump operation | 40% | 100% |
| Scent | 80% | 57.1% |
| Curl longevity | 40% | 28.6% |

See `docs/RETRIEVAL_EVALUATION.md` and `evaluation/retrieval/` for the exact labels,
rankings, uncertainty policy and small-sample limitations. Q1/Q2 are development
examples; Q3 is one additional-product check, not a rigorous independent benchmark.

A human-assisted structured evidence report is now implemented, with human
relevance/sufficiency judgments and cited source excerpts. Remaining requirements
include automated semantic sufficiency and contradiction assessment, broader
retrieval/citation evaluation, automatic evidence-report narrative generation,
frontend integration and broader evaluation. Backend task status/note updates and history are implemented. Immutable investigation
snapshot create/read, persisted human evidence reviews, and explicit persisted
task approval are implemented. LangGraph checkpoints and asynchronous execution
are not used; the approval boundary uses the persisted-state equivalent.
Private-upload security and a full import-manifest subsystem are also pending.
LLM integration remains deferred.

Current approval-patch validation: the user previously passed 167 tests. The patch adds 29 approval tests; 192 non-PyTorch tests passed in developer verification, and the expected full local suite is 196. See docs/TASK_APPROVAL.md.

Current progress-patch validation: 24 additional tests, 216 non-PyTorch tests passed in developer verification, and 220 expected in the full local suite. See docs/TASK_PROGRESS.md.
