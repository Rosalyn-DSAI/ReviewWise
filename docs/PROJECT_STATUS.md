# Testing and Status

## Implemented application workflow

Product-scoped browsing, local sentiment dashboards, CSV validation/preview/confirmation, optional ratings, bounded LangGraph investigations, saved evidence snapshots, searchable history, similar-question checks, human evidence review, optional Gemini drafts, explicit empty-field prefill, AI provenance, read-only submitted reviews with historical-version access, separate human task approval, task status changes, notes, and history are implemented in the source tree.

Implementation status and measured reliability are different. A function existing in the code does not establish that every live provider response or fresh platform setup has passed acceptance testing.

## Available evaluation evidence

- Saved held-out sentiment results for 973 reviews and 689 product groups without language filtering.
- Per-review predictions, a 20-error review sample, and a saved error-analysis document.
- Small keyword-retrieval evaluation records over 43 distinct reviews and 57 judgments.
- Unit, integration, API, database, evidence-review, and approval tests.

The saved metric files provide the recorded model results. They are not live Gemini evaluation results.

## Recorded live AI checks

The project operator completed four targeted checks on 20 November 2026.
See [Manual AI test record](../evaluation/ai_checks/manual_test_record.md) and
[Saved report response](../evaluation/ai_checks/AI-01_saved_report.json).

| Check | Recorded result | Evidence boundary |
|---|---|---|
| AI-01 Generation, prefill, submission and provenance | PASS | Saved API response records the model, matching draft IDs, llm_used=true and prefill_used=true |
| AI-02 Source accuracy and differing experiences | PASS | Operator manually compared two cited reviews, excerpts, experience labels and final answer; one case only |
| AI-03 No-evidence guard | PASS | A battery query returned insufficient evidence; no reviews or AI generation option appeared |
| AI-04 Invalid-key failure and manual fallback | PASS | AI generation failed with an invalid key; manual evidence review was still submitted successfully |

These are operator-run functional checks, not an independently replicated AI
benchmark. AI-01 has a saved response; AI-02 through AI-04 are operator-reported
observations. They do not establish accuracy across products or languages.

## Remaining validation boundaries

| Item | Status |
|---|---|
| Broader live AI citation and semantic support | One two-review case checked; representative evaluation is not claimed |
| Provider failure modes | Invalid-key failure checked; timeout, quota exhaustion and other failures not separately tested |
| Live AI latency and failure rates | No measured case summary is available |
| Evidence-review HTTP 422 | Earlier verbatim-excerpt rejection remains a historical observation, not a confirmed resolved defect |
| Fresh environment/browser acceptance | Current operator checks do not prove a clean installation on every supported machine |

### Verbatim-excerpt rejection

The observed response is:

```text
Excerpt must occur verbatim in the saved review text.
```

Possible causes include an edited quote, mismatched source review, invisible whitespace, punctuation changes, or literal newline differences. If an unchanged AI-prefilled excerpt fails, retain the investigation ID, excerpt, and saved source text to reproduce it. The validation should not be disabled simply to allow submission.

## Live AI evaluation checklist

When carrying out final provider checks, retain actual results rather than filling expected values as observations:

1. Generate a draft for a question with both favorable and unfavorable source experiences.
2. Compare every cited review ID and exact excerpt with the saved source.
3. Check whether each claim is supported and remains within the sample scope.
4. Verify no-evidence behavior and optional-provider failure handling.
5. Verify generation/prefill never implicitly submits a review or creates a task.
6. Record elapsed time, success/failure, and any manual edits for each deliberate run.

These cases are targeted quality checks, not a representative benchmark across all products, languages, or questions.

## Product limitations

The app is local and single-user. Authenticated identities, multi-user permissions, calibrated scores, neutral-class sentiment output, semantic vector evidence retrieval, and persistent dashboard prediction caching are outside the present implementation. Catalog title enrichment requires appropriate source records.

Keyword match counts and sample sentiment distributions do not measure product-wide prevalence or verified defects. Optional Gemini matching for existing questions is distinct from keyword evidence retrieval.


## Submitted review policy

Report editing is disabled in the UI and backend. Historical records and task references are retained.
