> Technical reference. For current application setup and configuration, use the [project README](../../README.md).

# ReviewWise Retrieval Evaluation

## Purpose

Evaluate whether source-linked keyword retrieval returns reviews that address a
user's question, separately from checking API correctness. This is a small
exploratory evaluation, not a system-wide benchmark or a model-training dataset.

## Evaluation data

| Query | Product | Question | Reviews | Relevant | Uncertain |
|---|---|---|---:|---:|---:|
| Q1 | B012Q9NGE4 | Does the shampoo bottle's pump work properly? | 14 | 2 | 1 |
| Q2 | B012Q9NGE4 | What do customers say about the shampoo's scent? | 14 | 7 | 0 |
| Q3 | B01M1OFZOG | Do the curls last? | 29 | 7 | 0 |

All reviews belong to:
`Amazon-Reviews-2023/All_Beauty/reservoir_sample_10000`.

Q1 and Q2 use the same 14 reviews. There are 43 distinct source reviews across
the two product scopes and 57 question-review judgments.

The evaluation scope is the `parent_asin` product group. Different child `asin`
values within a group are not evaluated as separate products.

## Reference labels

AI proposed candidate labels using `review_text`. One human reviewer reviewed
and confirmed the labels before the corresponding retrieval results were
evaluated. Ratings and sentiment predictions were not used as relevance labels.

- `relevant`: explicitly addresses the question.
- `irrelevant`: does not provide information addressing the question.
- `uncertain`: mentions the topic without clearly answering the question.

Only `relevant` labels count as positives in the reported metrics. Uncertain
labels remain visible and do not count as positives.

These labels are a human-reviewed reference, not independently verified ground
truth. No second-reviewer agreement was measured.

See `evaluation/retrieval/relevance_labels.json`.

## Retrieval configurations

### Baseline

- Exact lowercase alphabetic token overlap.
- Query stopword filtering.
- Score: number of distinct matched query terms.
- Tie-breaker: `review_id` ascending.
- Source text and source identifiers preserved.
- `limit=5`.

### Tokenization fix

The matching copy additionally:

- Normalizes straight and curly apostrophes.
- Removes attached apostrophe-s suffixes.
- Excludes single-letter query terms.

This does not expand contractions or add stemming, synonym matching, semantic
retrieval, or issue-specific relevance classification.

## Metrics

Let R_q be all reviews labeled relevant for question q.
Let T_5 be the first five returned reviews.

```text
Precision@5 = |T_5 intersect R_q| / 5
Recall@5 = |T_5 intersect R_q| / |R_q|
```

All recorded runs returned five reviews. If fewer than five are returned,
report the returned count and precision over actual returned reviews separately
from fixed-denominator Precision@5.

For a question with no relevant reference reviews, Recall@5 is undefined;
report it as N/A rather than assigning a perfect score.

## Recorded results

| Query | Configuration | Relevant in top 5 | Precision@5 | Recall@5 |
|---|---|---:|---:|---:|
| Q1 | Baseline | 2 | 40% | 100% |
| Q1 | Tokenization fix | 2 | 40% | 100% |
| Q2 | Baseline | 3 | 60% | 42.9% |
| Q2 | Tokenization fix | 4 | 80% | 57.1% |
| Q3 | Tokenization fix | 2 | 40% | 28.6% |

For Q2, Precision@5 increased by 20 percentage points and Recall@5 increased
by approximately 14.3 percentage points.

Q1 metrics did not change. Q3 has no recorded baseline run, so no before/after
improvement claim is made for Q3.

See `evaluation/retrieval/recorded_runs.json` for rankings and counts.

## Findings

1. Possessive and contraction suffix fragments created query noise. Removing
   the single-letter token `s` changed rankings.
2. Generic product terms can retrieve unrelated reviews. For example,
   `shampoo` does not establish relevance to pump operation.
3. Equal token scores do not imply equal semantic relevance. An unrelated
   review can rank above relevant reviews.
4. Exact matching does not automatically connect `scent` with `smell`, or
   lasting curls with descriptions such as `next day`.
5. Retrieval preserves differing customer experiences, but does not
   automatically identify disagreement or verify reported defects.
6. A high `matched_reviews` count is not a high relevance score. Matched counts
   describe keyword matches, not validated issue prevalence.

## Reproduction

1. Use the same local review corpus and product/source scopes.
2. Retain the exact code version for each configuration.
3. Start the existing FastAPI backend and open Swagger.
4. Use `GET /products/{parent_asin}/reviews/search`.
5. Supply the exact question, `source_dataset`, `parent_asin` and `limit=5`.
6. Do not substitute shortened keywords for the recorded full questions.
7. Do not use `/investigations/preview` for this evaluation, because LangGraph
   retry is outside the evaluated retrieval configuration.
8. Save the complete response for each run.
9. Resolve each returned `review_id` to its `source_dataset`, `parent_asin`
   and `source_row`, then join it to the reference labels.
10. Recalculate metrics and compare rankings with `recorded_runs.json`.

Scope checks:

- Q1 and Q2: `searched_reviews` must equal 14.
- Q3: `searched_reviews` must equal 29.
- No evidence from another product or source is permitted.

The recorded rankings and metrics can be recalculated from these files.
Re-running the historical baseline additionally requires the original pre-fix
`store.py` and the same corpus; these result records do not contain the
historical implementation or full source corpus. These files are an evaluation
record and instructions, not an automated evaluation runner.

## Automated validation

The user reported:

```text
Ran 60 tests in 2.211s
OK
```

These include retrieval and workflow regression tests. Passing functional tests
does not establish retrieval relevance quality.

## Limitations and evaluation roles

- Only three questions and two product groups were evaluated.
- The products and questions were selected from available review content,
  not randomly sampled.
- Q1 and Q2 were inspected during development and used to motivate the
  tokenization fix. Their post-fix results are development results.
- Q3 was evaluated on another product after the fix, without further code
  changes. One additional-product example is not a rigorous independent
  benchmark.
- Reference labels were AI-assisted and confirmed by one human reviewer.
- The uncertain label policy affects the reported metrics.
- All results concern a local sampled corpus, not full Amazon histories.
- Source rows must be interpreted within their product and dataset scope.
- This evaluation does not establish complete batch isolation, semantic
  relevance judgment, citation accuracy, or complaint prevalence.
- No LLM was called for the application retrieval runs.

## Next steps

Freeze the current implementation and expand the evaluation with additional
products and question types before making broader quality claims. Evaluate
citation/source correctness separately.

Keep LLM integration deferred. Record remaining RAG contract and LangGraph
requirements separately from this retrieval experiment.
