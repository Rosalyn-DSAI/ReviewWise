# User Guide

## Select the scope

Choose Dataset, Batch, and Product at the top of the application. The same external product identifier can exist in different datasets. Investigations and evidence remain bound to their dataset/product/batch scope.

Changing scope clears the current dashboard prediction view. It does not delete saved investigations or tasks. Use Investigation History and My Tasks to resume saved work.

## Product Library and sentiment dashboard

Source reviews retain their body, source review ID, customer star rating, helpful-vote count, and purchase-verification value. A missing rating appears as `Rating not provided`.

Click **Analyze product sentiment** to classify all reviews for the selected product and batch, not just the current page.

| Value | Meaning |
|---|---|
| Total reviews | All source reviews in this scope |
| Analyzed | Reviews with successful model predictions |
| Positive / Negative | Counts of the two predicted classes |
| Failed | Reviews that could not be classified, such as inputs without usable alphabetic content |
| Percentages | Class count divided by successfully analyzed reviews |

Positive is green and Negative is red. Each horizontal bar shows its count and percentage; hovering displays details. Use All, Positive, Negative, and Failed to filter the prediction list. The model version, generation time, and elapsed time appear under Analysis details.

Dashboard results are session state, not a persistent prediction table. Reanalyze after restarting the session or changing data. Scores are uncalibrated; a positive prediction is separate from the review's original stars.

## CSV import

Use the [CSV examples](../examples/README.md). Required fields are `product_id` and `review_text`; legacy `parent_asin` and `text` are also supported. `product_name` is the product display name; `title` is the review title.

Optional ratings must be blank or whole numbers from 1 to 5. Dates must be ISO-compatible; timezone-free dates are interpreted as UTC and stored as millisecond timestamps. If `date` and legacy `timestamp` are both supplied, they must agree.

Click Preview CSV, inspect counts and examples, and explicitly confirm the import. Validation errors report record numbers, ending line numbers, and reasons, up to the first 30 invalid records. The importer rejects the file rather than silently dropping invalid rows.

Duplicate review IDs or duplicate product/whitespace-normalized text/rating combinations within a file are rejected. Identical content under the same source is idempotent. Modified content forms a new batch; records across batches remain separately scoped. Conflicting product names for an existing product are not silently overwritten.

## Investigation

Enter a question and run the investigation. Retrieval uses keyword matching and deterministic ranking. If allowed, the local graph can retry a finite word-form variant once. This is not general semantic question answering.

Include sentiment requests the saved local classifier on returned evidence. Overall sentiment does not replace question-specific relevance or experience assessment. Matched counts measure keyword matches, not verified complaints.

Save the investigation to review it. Duplicate checks search existing questions within the same scope. Local matching uses normalization and shared terms. Optional Gemini matching compares question intent; it does not change review retrieval into vector search.

## Evidence Review fields

| Field | Intended entry |
|---|---|
| Relevance | Relevant, irrelevant, or uncertain with respect to the recorded question |
| Exact source excerpt | A contiguous verbatim excerpt from this saved review; required for relevant evidence |
| Review note | A short explanation of the evidence and its limits |
| Question-specific experience | Favorable, unfavorable, mixed, neutral, or not assessed; applies only to relevant evidence |
| Evidence sufficiency | Whether the returned evidence supports a scoped final answer |
| Overall rationale | Why the evidence is sufficient, insufficient, or uncertain |
| Final answer | A response supported by relevant cited evidence, allowed only when sufficient |

Excerpts must preserve wording, spaces, punctuation, and actual line breaks. Do not paraphrase, translate, join disjoint passages, or add ellipses in an excerpt. Browser wrapping may differ from literal newlines in the saved string. Notes and answers may summarize; source excerpts may not.

The backend checks source containment and scope. It does not establish semantic support or factual truth automatically.

## Optional AI drafting and prefill

1. Fill manually if AI is unnecessary; no key is required for that path.
2. Click Generate AI summary to request an optional draft from the saved investigation evidence.
3. Inspect findings and proposed fields. A successful original draft is archived for provenance, but the review is not submitted.
4. Click Use AI draft to prefill only if desired. Empty fields receive suggestions; existing entries are preserved.
5. Check and edit every proposed judgment, then explicitly submit the review.

A draft is marked as used for prefill only when at least one field was actually filled. Generating or loading a draft alone is not prefill. Load latest saved AI draft can retrieve a prior draft without filling the form.

Saved reports distinguish manual entry, generated-only drafts, and recorded AI prefill followed by human submission. Provenance includes model, generation time, original output, draft IDs, and human submission time. Manually copying AI text is not automatically recognized as a prefill action; the usage basis is explicitly frontend-reported prefill activity.

Unsubmitted fields and prefill markers are session state. After losing that session, reload the saved draft and choose prefill again if appropriate. Earlier reports without provenance are labeled legacy records; their AI usage is not reconstructed.

## Approvals, tasks, and history

A saved sufficient review with a final answer can support Task Suggestion. Save a proposal, then explicitly accept it, edit and confirm it, or decline it. Only approval creates a task. Replaying an identical decision does not create another task.

My Tasks defaults to unfinished tasks and shows product and investigation-question context. Use status controls and notes to record progress; inspect Task history for revisions. Available state transitions are enforced by the backend.

Investigation History supports searching and reopening saved records. Prefixes identify different objects: I- for investigations, TP- for task proposals, and T- for tasks.

The application records an explicit human submission action, but does not authenticate a person's identity. AI generation, prefill, and evidence submission do not bypass the separate task-approval gate.


## Submitted reviews are read-only

Submitted evidence reviews cannot be edited, updated, or deleted.
Before submission, check all assessments, source excerpts, rationale and final answer.
After submission, the report and its task references remain fixed.

Existing historical versions from earlier releases remain readable; no records
are removed or rewritten. The API rejects any additional review for an already
reviewed investigation, including requests from older frontend versions.
Identical successful submissions retried with the original idempotency key
still return the original saved report without creating another record.

For a genuinely new assessment, explicitly create a new investigation. Review
any duplicate warning before proceeding; this does not replace the old record
or change an existing task.

The file name EVIDENCE_REVIEW_POLICY.md is retained for older documentation links.
