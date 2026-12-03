# ReviewWise 

**Neural Network-Based Sentiment Analysis and Human-Guided Product Investigation for Decision Support**

Customer reviews contain valuable information about a product, but reading hundreds of them can be time-consuming. A positive or negative sentiment label helps summarize feedback, yet it may overlook a specific complaint. For example, a customer may like a product while reporting that its packaging is difficult to use.

We developed ReviewWise to help users understand customer feedback, investigate specific product concerns using original reviews, and decide whether further action is necessary.

The project combines neural network research with a working local application. We compared three Multilayer Perceptron (MLP) configurations and a Long Short-Term Memory (LSTM) network against Logistic Regression, then integrated the best-performing configuration into the application.

![ReviewWise Product Library and sentiment dashboard](reports/reviewwise_web_images/01_Product_Library_Sentiment_Dashboard.png)

**92.09% held-out accuracy | 0.8934 macro-F1 | 973 test reviews | 75% fewer MLP parameters (approximately)**

## How ReviewWise works

| Workspace | What users can do |
| --- | --- |
| **Product Library** | Browse customer reviews, import a CSV file and analyze the sentiment of reviews for a selected product. |
| **Investigation** | Ask a product-specific question and retrieve matching reviews, with optional sentiment predictions. |
| **Evidence Review** | Examine relevant reviews, cite original excerpts, assess whether the evidence supports an answer and submit a report. Gemini can optionally assist with drafting. |
| **Investigation History** | Reopen saved investigations, evidence reports and previous decisions. |
| **My Tasks** | Track approved follow-up tasks, update their status, add notes and view progress history. |

### From customer feedback to a decision

In one investigation, we asked whether cotton pads leave pieces of cotton on the face. ReviewWise searched 13 reviews, matched seven and returned five for examination.

![Product investigation and retrieval results](reports/reviewwise_web_images/04_Product_Investigation_Search_Results.png)

One retrieved review stated, “Dislike the little pieces of cotton left on my face.” Although the MLP predicted positive sentiment, the optional Gemini draft identified the complaint as relevant to the question. Two of the complaints identified in this investigation had also been misclassified during the held-out model evaluation.

The user examines the original evidence, submits a report and decides whether to approve, edit or decline a proposed task. A task is created only after explicit human approval.

![Task created after human editing and approval](reports/reviewwise_web_images/23_Approved_Edited_Task_Confirmation.png)

This illustrates why ReviewWise does not exclude reviews simply because the sentiment classifier predicts positive. A sentiment prediction is not a substitute for examining the customer's actual experience.

## Dataset and model development

We used the [Amazon Reviews 2023](https://huggingface.co/datasets/McAuley-Lab/Amazon-Reviews-2023) All Beauty category. We scanned 701,528 records and selected 10,000 reviews through reservoir sampling (seed 42). This allowed us to sample the entire source without loading all the records into memory.

We cleaned the review text, assigned negative labels to one- and two-star reviews and positive labels to four- and five-star reviews. We excluded three-star reviews and 21 eligible reviews without usable alphabetic text, leaving 9,210 reviews for sentiment classification. Only review text was used as model input, not star ratings.

| Training | Validation | Held-out test |
| ---: | ---: | ---: |
| 7,305 | 932 | 973 |

Reviews were split by parent product so that the same product group could not appear in more than one partition. Text transformations and vocabulary were fitted using training data only.

### Models we compared

- **Logistic Regression:** A linear baseline for comparing the performance of the neural networks.
- **Full TF-IDF MLP:** Uses 20,000 numerical text features.
- **Chi2-2000 and Chi2-5000 MLPs:** Use chi-square feature selection to retain 2,000 or 5,000 of the original features.
- **LSTM:** Processes tokens in their original order using learned embeddings and memory gates to investigate whether word order improves classification.

The MLP configurations use 64 hidden neurons, ReLU activation, dropout of 30% and two output logits. Both neural architectures were trained on a CPU using weighted cross-entropy, Adam (learning rate 0.001), batches of 128 and up to 10 epochs. Model selection was based on validation macro-F1 to give both sentiment classes equal importance in the evaluation.

[Research pipeline](reports/diagrams/ReviewWise_Research_Pipeline.png) | [MLP architecture](reports/diagrams/ReviewWise_MLP_Architecture.png) | [LSTM architecture](reports/diagrams/ReviewWise_LSTM_Architecture.png) | [Simplified LSTM explanation](reports/diagrams/ReviewWise_LSTM_Simplified.png)

## Experimental results

### Model comparison on the validation set

| Model | Accuracy | Macro-F1 | Negative recall |
| --- | ---: | ---: | ---: |
| **Chi2-5000 MLP** | **92.38%** | **0.8892** | 83.74% |
| Chi2-2000 MLP | 91.42% | 0.8771 | 83.74% |
| Full TF-IDF MLP | 90.88% | 0.8721 | **85.71%** |
| LSTM | 87.77% | 0.8294 | 79.31% |
| Logistic Regression | 87.88% | 0.7797 | 47.78% |

![Validation model performance comparison](reports/figures/Validation%20Model%20Performance%20Comparison.png)

We selected Chi2-5000 because it achieved the highest validation macro-F1 while reducing the number of trainable parameters from 1,280,194 to 320,194 compared with the full TF-IDF MLP. In our experiment, a smaller model performed better overall.

### Held-out evaluation of the selected model

| Accuracy | Macro-F1 | Negative recall | Positive recall |
| ---: | ---: | ---: | ---: |
| 92.09% | 0.8934 | 83.40% | 94.95% |

The selected model correctly classified 896 of 973 reviews from 689 product groups not used for training or validation. Of the 77 errors, we examined 20, including 12 containing mixed opinions. These findings demonstrate the limitations of assigning a single sentiment label to an entire review.

[Confusion matrix](reports/figures/Held-Out%20Confusion%20Matrix.png) | [Saved test metrics](evaluation/sentiment_heldout/metrics.json) | [Error categories](reports/figures/Annotated%20Error%20Categories.png)

### Evidence retrieval evaluation

We separately evaluated keyword retrieval using three product questions across 43 distinct reviews. Precision@5 measures how many of the five returned reviews are relevant, while Recall@5 measures how many of all relevant reviews in the selected product scope were retrieved.

| Question | Precision@5 before / after | Recall@5 before / after |
| --- | ---: | ---: |
| Pump operation | 0.40 / 0.40 | 1.00 / 1.00 |
| Shampoo scent | 0.60 / 0.80 | 0.429 / 0.571 |
| Lasting curls | Not recorded / 0.40 | Not recorded / 0.286 |

Correcting possessive-word matching improved shampoo scent retrieval from three to four relevant results out of seven. Some relevant reviews were still missed. This was a small exploratory evaluation, not a general measure of retrieval accuracy.

See [Retrieval evaluation](docs/reference/RETRIEVAL_EVALUATION.md) for the questions, reference judgments and limitations.

## System architecture and tools

![ReviewWise application architecture](reports/diagrams/ReviewWise_Application_Architecture.png)

| Technology | Purpose |
| --- | --- |
| Python, Jupyter, pandas, scikit-learn and PyTorch | Data preparation, model training and evaluation |
| Streamlit | Application interface |
| FastAPI and Uvicorn | Backend API and local server |
| LangGraph | Coordinates the keyword-based investigation workflow |
| SQLite | Stores reviews, investigations, evidence reports, approvals and task history |
| Google Gemini (optional) | Drafts evidence assessments and helps compare similar investigation questions |

Training is separate from the application. ReviewWise loads the saved TF-IDF vectorizer, chi-square selector and Chi2-5000 MLP for predictions. Starting the application does not retrain the model. Local prediction, keyword retrieval, manual review and task management work without Gemini or internet access after installation.

See the [architecture documentation](docs/ARCHITECTURE.md) for detailed diagrams and editable Draw.io sources.

## Getting started

### 1. Installation

#### Requirements

- Python **3.11**. The recorded Windows runtime is **3.11.9**.
- Windows PowerShell for the commands below. A POSIX alternative is provided afterward.
- Network access for initial dependency installation and optional Gemini calls.
- A trusted set of saved model files in `models/provisional/`.

The application uses FastAPI, Uvicorn, Streamlit, SQLite, PyTorch, scikit-learn, and local LangGraph. No separate LangGraph server is required.

#### Windows PowerShell

**Step 1: Check your Python installation.** In PowerShell, run:

```powershell
py --list
```

ReviewWise uses **Python 3.11** (the recorded Windows environment used **3.11.9**). If the output does not show Python 3.11, install it before proceeding:

1. Download the **Windows installer (64-bit)** from the [official Python 3.11.9 release page](https://www.python.org/downloads/release/python-3119/).
2. Run the installer. Choose **Add python.exe to PATH** if the option is available.
3. Close and reopen PowerShell (or the VS Code terminal), then check again:

   ```powershell
   py --list
   py -3.11 --version
   ```

You can keep other installed Python versions (for example, Python 3.13). Installing Python 3.11 alongside them does not require uninstalling your current version. Do **not** substitute `python` or `py -3` for `py -3.11`: those commands may use a different, untested version.

**Step 2: Create the virtual environment.** Open a terminal in the project root, where this README, `backend/`, and `frontend/` are located, and run:

```powershell
cd "C:\path\to\ReviewWise"
py -3.11 -m venv .venv
```

**Step 3: Install dependencies.** Run the following command only after the virtual environment has been created successfully:

```powershell
& .\.venv\Scripts\python.exe -m pip install -r requirements-app.txt
```

**Common setup error:** `No suitable Python runtime found` means the Python launcher cannot locate Python 3.11. Complete Step 1 before trying again. If `.\.venv\Scripts\python.exe` is not recognized, the virtual environment was not created successfully; repeat Step 2 after fixing your Python installation.

Calling the environment's Python directly avoids PowerShell activation-policy issues. If an existing Python 3.11 environment already runs ReviewWise successfully, reuse it rather than recreating it.

Dependency groups:

| File | Purpose |
|---|---|
| `requirements-app.txt` | Complete application: API, graph, classifier, frontend, and API test dependencies |
| `requirements-api.txt` | FastAPI, Uvicorn, LangGraph, model inference, and HTTP test tools |
| `requirements-frontend.txt` | Streamlit frontend |
| `requirements.txt` | Saved-model inference dependencies |
| `requirements-research.txt` | Additional packages for reproducing notebooks |

For closer matching to the recorded Windows package versions, optionally install with the supplied constraints:

```powershell
& .\.venv\Scripts\python.exe -m pip install -r requirements-app.txt -c config/windows_environment_constraints.txt
```

The [environment snapshot](config/windows_environment_snapshot.json) records installed distribution versions. The constraints are an observed Windows environment specification, not a universally tested cross-platform lockfile. Matching scikit-learn and joblib versions is particularly relevant when loading saved artifacts.


#### Linux or macOS

With Python 3.11 installed:

```bash
cd /path/to/ReviewWise
python3.11 -m venv .venv
./.venv/bin/python -m pip install -r requirements-app.txt
```

Use `./.venv/bin/python` in place of the Windows Python path in later commands. A fresh Linux or macOS installation has not been separately acceptance-tested.

Before the first startup, run the integrity checks and saved-model smoke test in [Verify the saved model](#2-verify-the-saved-model) and [Testing and documentation](#testing-and-documentation).

The supplied project archive includes saved model files and a local SQLite database. The raw data, processed data and local database are excluded from Git by the repository's ignore rules. If using a Git clone without these files, follow [Data and Models](docs/DATA_AND_MODELS.md) to prepare the data and database, and obtain the trusted saved model artifacts if they are absent. You can also import your own review CSV.

### 2. Verify the saved model

```powershell
& .\.venv\Scripts\python.exe -m scripts.model_artifacts verify
& .\.venv\Scripts\python.exe -m scripts.smoke_inference
```

These checks verify and load the existing model without retraining it.

### 3. Start the application

Run both processes from the project root in separate terminals.

**Terminal A: FastAPI backend**

```powershell
& .\.venv\Scripts\python.exe -m uvicorn backend.main:app --host 127.0.0.1 --port 8000
```

**Terminal B: Streamlit frontend**

```powershell
& .\.venv\Scripts\python.exe -m streamlit run frontend/app.py --server.address 127.0.0.1 --server.port 8501
```
**First-time Streamlit startup:** If Streamlit displays a welcome message asking for an email address, leave the field blank and press **Enter**.

| Address | Purpose |
|---|---|
| [http://127.0.0.1:8501/](http://127.0.0.1:8501/) | User-facing application |
| [http://127.0.0.1:8000/docs](http://127.0.0.1:8000/docs) | Interactive Swagger API documentation |
| [http://127.0.0.1:8000/health](http://127.0.0.1:8000/health) | Saved-model readiness check |
| [http://127.0.0.1:8000/datasets](http://127.0.0.1:8000/datasets) | Scoped library dataset list |

Keep both terminals open. Stop either process with `Ctrl+C`. On later sessions, restart the servers; do not recreate the environment or reimport existing data.

The database included in the project archive provides product-library data and saved application records. Its default location is `data/application/reviewwise.sqlite3`. Instructions for constructing a separate database are in [Data and Models](docs/DATA_AND_MODELS.md).

On Linux or macOS, use `./.venv/bin/python` instead of the Windows Python path in the commands above.

### 4. Connect Gemini (optional)

To enable AI-assisted evidence review, obtain a Gemini API key from [Google AI Studio](https://aistudio.google.com/apikey). Before starting the backend, enter the following in its PowerShell terminal:

```powershell
$key = Read-Host "Paste your Gemini API key" -AsSecureString
$env:GEMINI_API_KEY = [System.Net.NetworkCredential]::new("", $key).Password
Remove-Variable key
```

Restart the backend in the same terminal. Never commit the key or include it in screenshots. The application does not automatically load `.env` files.

On Evidence Review, select **Generate AI summary**, inspect the draft and optionally use it to fill empty fields. Verify all suggestions against the original reviews before submission. Gemini does not classify sentiment for the local model or approve tasks automatically. When requesting AI assistance, selected question and review text may be sent to Google; see [Configuration](docs/CONFIGURATION.md).

<details>
<summary>Optional Gemini connectivity check</summary>

This sends one request to the configured provider and may consume quota. It is not required to use ReviewWise locally.

```powershell
$geminiHeaders = @{ "x-goog-api-key" = $env:GEMINI_API_KEY }
$geminiBody = @{ contents = @(@{ parts = @(@{ text = "Reply with OK." }) }) } | ConvertTo-Json -Depth 6
$geminiReply = Invoke-RestMethod -Method Post `
    -Uri "https://generativelanguage.googleapis.com/v1beta/models/gemini-3.5-flash-lite:generateContent" `
    -Headers $geminiHeaders -ContentType "application/json" -Body $geminiBody
$geminiReply.candidates[0].content.parts.text
Remove-Variable geminiHeaders, geminiBody, geminiReply
```

</details>

### 5. Import your own reviews

Open Product Library and select **Import reviews from CSV**. The required columns are `product_id` and `review_text`; product names, review IDs, ratings and dates are optional. Save the file as UTF-8 CSV, preview the records and confirm the import. Invalid files are rejected with validation messages.

See the [CSV examples](examples/README.md) and [User Guide](docs/USER_GUIDE.md) for accepted fields and the full application workflow.

## Project structure

```text
ReviewWise/
├── backend/              # API, saved-model prediction and investigation logic
├── frontend/             # Streamlit interface
├── notebooks/            # Dataset exploration, model training and test evaluation
├── models/provisional/   # Saved models, text transformations and training histories
├── data/                 # Local datasets, split records and application database
├── evaluation/           # Sentiment, retrieval and AI check results
├── reports/              # Figures, architecture diagrams and application screenshots
├── scripts/              # Imports, model checks and evaluation tools
├── tests/                # Automated application tests
├── config/               # Environment settings and file checksums
├── examples/             # Sample CSV files
└── docs/                 # Detailed technical and user documentation
```

## Testing and documentation

Run the following from the project root after installing the dependencies:

```powershell
& .\.venv\Scripts\python.exe -m scripts.check_project_package
& .\.venv\Scripts\python.exe -m unittest discover -s tests -v
```

The repository includes automated tests, saved evaluation results and recorded manual AI checks. These checks do not establish that every provider response or fresh installation will succeed. Do not rerun training or tune the model on the held-out test set as part of routine setup.

| Documentation | What it covers |
| --- | --- |
| [User Guide](docs/USER_GUIDE.md) | Application pages, imports, evidence review and tasks |
| [Data and Models](docs/DATA_AND_MODELS.md) | Dataset, saved models and database preparation |
| [Architecture](docs/ARCHITECTURE.md) | Research and application architecture |
| [Configuration](docs/CONFIGURATION.md) | Gemini credentials, ports and database settings |
| [Acceptance Testing](docs/ACCEPTANCE_TESTING.md) | Steps to verify the application |
| [Testing and Status](docs/PROJECT_STATUS.md) | Recorded checks and remaining validation gaps |
| [All documentation](docs/README.md) | Additional development, maintenance and interface guides |

## Limitations and future improvements

- Our research used one product category, rating-derived sentiment labels and one fixed product-group split. Future work should use larger datasets and independently annotated sentiment labels.
- Binary classification cannot fully represent mixed opinions. Keyword retrieval can miss relevant reviews, particularly when different words describe the same concern. Semantic retrieval is a possible future improvement.
- Gemini may be unavailable or produce suggestions that require correction. Manual evidence review remains available, and better error handling is a future improvement.
- ReviewWise is a local, single-user application without authentication. Further evaluation of real user decisions and additional security controls would be needed before wider deployment.

The source data may contain original review identifiers and text. Review the dataset's redistribution terms before publishing raw reviews, local databases or other records containing source data.

## Project team

Ruyi Gai and Chukwunonyelum Rosalyn Ezeako  
CS 5720: Neural Network and Deep Learning, University of Central Missouri

**ReviewWise supports human judgment, rather than replacing it.**
