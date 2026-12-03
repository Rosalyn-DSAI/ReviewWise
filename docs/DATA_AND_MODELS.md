# Data and Models

## Stored data

| Path | Purpose |
|---|---|
| `data/raw/all_beauty_raw_sample_10000.jsonl` | Authoritative fixed sample with original record structure |
| `data/raw/all_beauty_raw_sample_10000.csv` | Tabular representation for inspection |
| `data/raw/all_beauty_sampling_manifest.json` | Dataset source, revision, sampling method, seed, and JSONL checksum |
| `data/processed/all_beauty_sentiment_candidates.csv` | Prepared sentiment-classification candidates |
| `data/processed/all_beauty_split_manifest_provisional.csv` | Product-group split assignments |
| `data/processed/validation_model_comparison_provisional.csv` | Saved validation comparison |
| `data/application/reviewwise.sqlite3` | Active library, investigations, reviews, AI drafts, approvals, and task history |
| `data/catalog/README.md` | Optional source-backed catalog-title import format |

The fixed sample comes from Amazon Reviews 2023 All Beauty. Its manifest records reservoir sampling with seed 42, 701,528 scanned records, and 10,000 sampled reviews. It preserves the original source revision and JSONL checksum.

The expanded application batch contains 9,994 usable reviews. The smaller demonstration batch contains 338 reviews, and additional CSV test batches are present. Different scopes can contain overlapping source reviews; their totals should not be interpreted as independent customer counts.

Original text and language are preserved. Raw records can contain source identifiers such as user_id; keeping the application database does not make every raw file anonymous. Existing ignore rules exclude raw data and local application state from automatic Git tracking. Public redistribution requires an appropriate source-data arrangement.

## Active sentiment model

Inference uses these files in `models/provisional/`:

- tfidf_vectorizer.joblib
- chi2_5000.joblib
- mlp_chi2_5000.pt
- model_artifact_manifest.json

The pipeline is TF-IDF, chi-square feature selection to 5,000 features, and a two-class PyTorch MLP. The manifest records model identity, artifact sizes and SHA-256 values, and the recorded environment. Other MLP checkpoints, the LSTM model, and training histories are retained experiment artifacts; they are not selected dynamically by the frontend.

```powershell
& .\.venv\Scripts\python.exe -m scripts.model_artifacts verify
& .\.venv\Scripts\python.exe -m scripts.smoke_inference
```

The first command verifies unchanged files. The second loads trusted existing artifacts and runs inference. Neither command trains a model. Integrity checks do not establish accuracy, calibration, or the safety of arbitrary serialized files from another source.

## Saved held-out evaluation

The original product-group test split contains 973 reviews across 689 product groups, without language filtering. Ratings provide the reference labels: 1–2 stars are negative, 4–5 stars are positive. Three-star reviews are outside this binary labeling scheme.

| Metric | Value |
|---|---:|
| Accuracy | 0.9208633094 |
| Macro F1 | 0.8933801817 |
| Negative precision | 0.8445 |
| Negative recall | 0.8340 |
| Negative F1 | 0.8392 |
| Positive precision | 0.9456 |
| Positive recall | 0.9495 |
| Positive F1 | 0.9475 |

Confusion matrix, with true classes as rows and predictions as columns:

| True / Predicted | Negative | Positive |
|---|---:|---:|
| Negative | 201 | 40 |
| Positive | 37 | 695 |

There are 77 incorrect predictions. `evaluation/sentiment_heldout/` contains metrics, per-review predictions, an annotated 20-error sample, and the saved error-analysis document. These are recorded experimental outputs, not newly regenerated results.

Do not use the held-out test results for further model selection or tuning. Routine application startup does not require repeating this evaluation. The evaluator refuses to overwrite its output directory; use a separate project copy for an intentional reproduction while retaining the original outputs.

## Retrieval evaluation

`evaluation/retrieval/` stores 43 distinct source reviews represented by 57 question-review judgments over three questions and five recorded runs. Candidate labels were AI-assisted and human-reviewed; they are not independent multi-reviewer ground truth.

See the [recorded retrieval evaluation](reference/RETRIEVAL_EVALUATION.md) for Precision@5, Recall@5, and scope limitations. This small keyword-retrieval evaluation is separate from live Gemini draft quality.

## Notebooks and figures

- `notebooks/01_dataset_exploration.ipynb`: sample acquisition and quality assessment.
- `notebooks/02_preprocessing_features.ipynb`: prepared candidates, product-group splits, features, model experiments, and validation outputs.
- `notebooks/03_held-out_evaluation.ipynb`: held-out model evaluation, classification metrics, confusion matrix, sentiment error analysis, and model limitations.
- `reports/figures/`: saved experiment figures.
- `reports/diagrams/`: editable architecture and workflow diagrams and their exported figures.

Notebook content and outputs remain available for inspection. Executing all cells can reacquire data or overwrite generated research artifacts; it is not required to run the application. Launch from the project root and use the intended Python kernel.

## Construct a separate database

The existing database is ready for normal use. To intentionally create an independent library without changing it, choose a new filename and pass it explicitly to every import command. Run with application writers stopped.

```powershell
# Use a new database filename; do not substitute the active filename unintentionally.
& .\.venv\Scripts\python.exe -m scripts.seed_product_library `
    --db data/application/reviewwise_fresh.sqlite3

# Inspect the legacy-to-scoped migration first.
& .\.venv\Scripts\python.exe -m scripts.migrate_library_scope `
    --db data/application/reviewwise_fresh.sqlite3

# Apply only to the independent database just created.
& .\.venv\Scripts\python.exe -m scripts.migrate_library_scope `
    --db data/application/reviewwise_fresh.sqlite3 --apply

# Optionally add the expanded fixed sample as a separate scope.
& .\.venv\Scripts\python.exe -m scripts.import_scoped_library `
    --db data/application/reviewwise_fresh.sqlite3 `
    --source data/raw/all_beauty_raw_sample_10000.jsonl `
    --dataset-id D-all-beauty-expanded `
    --batch-id B-all-beauty-sample-10000 `
    --source-dataset "Amazon All Beauty (expanded sample)"
```

Select that independent database in the backend terminal before startup:

```powershell
$env:REVIEWWISE_DB_PATH = (Resolve-Path data/application/reviewwise_fresh.sqlite3).Path
```

A separately constructed database does not contain the active database's saved investigations, approvals, or task history. This procedure is optional administration, not part of ordinary startup.
