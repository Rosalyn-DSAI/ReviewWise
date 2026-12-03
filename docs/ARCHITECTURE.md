# Architecture

## Research pipeline and neural network architectures

The offline research workflow is separate from application inference. Dataset exploration and quality assessment are recorded in `notebooks/01_dataset_exploration.ipynb`. Candidate preparation, product-group splitting, feature extraction, model training, and validation comparison are recorded in `notebooks/02_preprocessing_features.ipynb`. The saved held-out predictions and annotated error sample are verified and analyzed in `notebooks/03_held-out_evaluation.ipynb`.

The three MLP configurations use separate trained weights and the same layer structure: a 64-unit fully connected hidden layer, ReLU, dropout of 0.3, and two output logits. The input dimensions are 20,000, 2,000, and 5,000 features. The embedding-based LSTM is a research comparison model, not an active inference model. Model selection uses validation macro F1; the held-out test results are not used for tuning.

| Diagram | Editable source | Figure |
|---|---|---|
| Complete research pipeline | [Draw.io](../reports/diagrams/ReviewWise_Research_Pipeline.drawio) | [PNG](../reports/diagrams/ReviewWise_Research_Pipeline.png) |
| MLP architecture | [Draw.io](../reports/diagrams/ReviewWise_MLP_Architecture.drawio) | [PNG](../reports/diagrams/ReviewWise_MLP_Architecture.png) |
| LSTM architecture | [Draw.io](../reports/diagrams/ReviewWise_LSTM_Architecture.drawio) | [PNG](../reports/diagrams/ReviewWise_LSTM_Architecture.png) |
| Application architecture | [Draw.io](../reports/diagrams/ReviewWise_Application_Architecture.drawio) | [PNG](../reports/diagrams/ReviewWise_Application_Architecture.png) |
| Simplified database entity relationships | [Draw.io](../reports/diagrams/ReviewWise_Database_Entity_Relationships.drawio) | [PNG](../reports/diagrams/ReviewWise_Database_Entity_Relationships.png) |
| End-to-end user workflow | [Draw.io](../reports/diagrams/ReviewWise_End_to_End_User_Workflow.drawio) | [PNG](../reports/diagrams/ReviewWise_End_to_End_User_Workflow.png) |

## Components

![ReviewWise Application Architecture](../reports/diagrams/ReviewWise_Application_Architecture.png)

[Editable Draw.io source](../reports/diagrams/ReviewWise_Application_Architecture.drawio)

The frontend uses HTTP APIs rather than reading SQLite directly. Gemini is invoked only for explicit AI drafting or optional question matching. Local sentiment analysis uses the saved classifier.

## Investigation and approval flow

![ReviewWise End-to-End User Workflow](../reports/diagrams/ReviewWise_End_to_End_User_Workflow.png)

[Editable Draw.io source](../reports/diagrams/ReviewWise_End_to_End_User_Workflow.drawio)

The local graph coordinates bounded retrieval and report decisions. The approval gate uses persisted SQLite state, transactions, and idempotency keys. It is separate from a hosted LangGraph service or cloud checkpointer.

## Key modules

| Module | Responsibility |
|---|---|
| `backend/main.py` | FastAPI application and route registration |
| `backend/dependencies.py` | Cached verified model loading |
| `backend/ml/sentiment_service.py` | Saved TF-IDF, chi-square selection, and MLP inference |
| `backend/library/scoped_store.py` | Dataset/product/batch isolation and storage |
| `backend/library/csv_import.py` | CSV parsing and validation |
| `backend/library/product_sentiment.py` | Read-only sentiment aggregation for all reviews in a product scope |
| `backend/investigations/scoped_workflow.py` | Scoped library integration with the investigation graph |
| `backend/investigations/persistence.py` | Immutable investigation results and evidence identities |
| `backend/investigations/evidence_report.py` | Exact citation validation, reviews, reports, and next-step guidance |
| `backend/investigations/gemini_summary.py` | Provider transport and structured draft validation |
| `backend/investigations/ai_provenance.py` | Saved original AI drafts and provenance checks |
| `backend/investigations/history.py` | Search and local/optional Gemini question matching |
| `backend/investigations/task_approval.py` | Explicit human decisions and atomic task creation |
| `backend/investigations/task_progress.py` | Status updates, notes, and progress history |

## Persistence

| Tables | Content |
|---|---|
| `products`, `reviews` | Earlier library compatibility data used by legacy routes |
| `rw_datasets`, `rw_batches`, `rw_products`, `rw_batch_products`, `rw_reviews` | Current scoped review library |
| `rw_investigations`, `rw_investigation_evidence` | Saved investigation snapshots and linked evidence |
| `rw_evidence_reviews` | Submitted judgments, report snapshots, checksums, and submission time |
| `rw_ai_review_drafts` | Original AI output, model, generation time, and integrity values |
| Proposal, decision, task, and progress tables | Approval state and task lifecycle; see corresponding module DDL |

Missing star ratings remain null; predictions do not fill them in. Dashboard predictions are held in the frontend session rather than a persistent prediction cache. Saved investigations refer to their original evidence snapshot rather than silently requerying later imports.

Static artifacts and evaluation results remain in their filesystem directories. The keyword evidence retriever does not use embeddings or a vector database. Historical-question semantic matching is a separate optional function.


## Read-only reviews

A write transaction rejects additional reviews after the first submission. Identical idempotency-key retries return the existing record. Historical version decoding and read endpoints remain available for compatibility.
