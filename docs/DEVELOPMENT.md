# Development

## Environment and working directory

Run commands from the project root. Install `requirements-app.txt` for the application. Add `requirements-research.txt` only when working with notebooks. Backend module paths, data paths, model paths, and test locations are intentionally stable.

The dependency ranges support the application groups, while `config/windows_environment_constraints.txt` captures observed Windows package versions. It is not a guarantee that every operating system or package index reproduces the same environment.

## Source layout

- `backend/main.py`: API registration and model prediction endpoint.
- `backend/library/`: legacy and scoped SQLite access, CSV validation, and product sentiment aggregation.
- `backend/investigations/`: bounded graph logic, snapshots, reports, optional provider calls, history, approvals, and progress.
- `frontend/app.py`: Streamlit views and HTTP requests.
- `scripts/`: maintenance, import, integrity, and evaluation entry points.
- `tests/`: model, API, database, retrieval, review, and task tests.

See [Architecture](ARCHITECTURE.md) for module responsibilities and storage boundaries.

## Maintenance and evaluation scripts

| Entry point | Purpose |
|---|---|
| `scripts.check_project_package` | Standard-library syntax, static checksums, notebook structure, and read-only SQLite checks |
| `scripts.model_artifacts verify` | Verify the active three-file model bundle |
| `scripts.smoke_inference` | Load the saved classifier and predict two fixed examples |
| `scripts.seed_product_library` | Build the early demonstration library from the fixed sample |
| `scripts.migrate_library_scope` | Dry-run or apply a legacy-to-scoped library migration |
| `scripts.import_scoped_library` | Import a JSONL source under explicit dataset and batch identities |
| `scripts.import_catalog_titles` | Import titles and source URLs for a specified dataset |
| `scripts.evaluate_sentiment_test` | Evaluate the saved model on the original product-group held-out split |
| `scripts.export_sentiment_errors` | Produce an error-review sheet from saved predictions |

Use `--help` for script-specific arguments. If targeting another database, pass its `--db` path explicitly where supported rather than assuming every CLI tool inherits the environment override. Do not rerun import, training, or final evaluation as a startup ritual.

## Functional tests

```powershell
& .\.venv\Scripts\python.exe -m unittest discover -s tests -v
```

Targeted checks:

```powershell
& .\.venv\Scripts\python.exe -m unittest discover -s tests -p test_product_sentiment_dashboard.py -v
& .\.venv\Scripts\python.exe -m unittest discover -s tests -p test_csv_optional_fields.py -v
& .\.venv\Scripts\python.exe -m unittest discover -s tests -p test_ai_review_provenance.py -v
& .\.venv\Scripts\python.exe -m unittest discover -s tests -p test_review_revisions.py -v
& .\.venv\Scripts\python.exe -m unittest discover -s tests -p test_evidence_report.py -v
& .\.venv\Scripts\python.exe -m unittest discover -s tests -p test_task_approval.py -v
& .\.venv\Scripts\python.exe -m unittest discover -s tests -p test_task_progress.py -v
```

The tests exercise exact citations, scope collisions, malformed input, immutable snapshots, idempotency, explicit approvals, and task updates. Some tests require real saved model artifacts; others use test doubles. They do not replace browser acceptance or live provider evaluation.

Use temporary databases for new tests. Never clear the active database to make a test pass. Treat source-review text as data even when it resembles instructions.

## Notebooks

Install the research group and register an explicit kernel:

```powershell
& .\.venv\Scripts\python.exe -m pip install -r requirements-research.txt
& .\.venv\Scripts\python.exe -m ipykernel install --user --name reviewwise --display-name "Python (ReviewWise)"
& .\.venv\Scripts\python.exe -m jupyterlab
```

Select Python (ReviewWise). The notebooks resolve the root from the project directory or `notebooks/`; launching from unrelated directories may write to the wrong place. Inspect existing saved data before executing sampling or training cells.

## API development

Start FastAPI and use `http://127.0.0.1:8000/docs` for current request models. State-changing investigation, evidence-review, approval, and task-update routes document their `Idempotency-Key` requirements. CSV preview/commit uses the explicit confirmed batch identity.

Keep the source snapshot, human review, task proposal, approval decision, and task update as distinct operations. Draft generation must not create a review or task implicitly. Optional provider failure must not remove the manual path.

## Collaboration

Update the main README and relevant guides when behavior changes. Keep real keys out of code and notebooks. The ignore rules exclude local environment files, data, active databases, and recovery snapshots from normal Git tracking; a repository therefore needs an agreed way to provide permitted data and model artifacts to collaborators.

There is no authenticated multi-user service or production deployment configuration. Do not infer public-deployment readiness from local tests.
