> Technical reference. For current application setup and configuration, use the [project README](../../README.md).

# ReviewWise - Reproducible Saved-Model Inference

ReviewWise trains models **offline** and saves them for the application to use. This guide explains how another developer can load the existing **provisional TF-IDF → chi-square → MLP** classifier, verify its artifacts and run the inference tests **without training again**.

For the complete Jupyter research setup, begin with [Notebook Environment Setup](../DEVELOPMENT.md#notebooks). For the HTTP API and SQLite library, use [FastAPI Quick Start](../../README.md#4-start-the-application).

## 1. Work inside the existing ReviewWise project

The reproducibility scripts, tests, and dependency files are already part of this repository. Do not replace `backend/ml/sentiment_service.py` or trained checkpoints when setting up another environment. Run all commands from the **project root**.

You need Python **3.11**, a trusted copy of the saved model artifacts, `requirements.txt` and the supplied scripts/tests. Conda activation, Anaconda Prompt and changes to a PowerShell profile are **not required** for a portable inference setup.

## 2. Create a Python environment once

**Windows - Command Prompt**

```cmd
py -3.11 -m venv .venv
.venv\Scripts\python.exe -m pip install -r requirements.txt
```

**Windows - PowerShell**

```powershell
py -3.11 -m venv .venv
& .\.venv\Scripts\python.exe -m pip install -r requirements.txt
```

**macOS or Linux**

```bash
python3.11 -m venv .venv
.venv/bin/python -m pip install -r requirements.txt
```

Use the corresponding `.venv` Python executable in the rest of this guide instead of an unrelated system `python`. Direct execution works **without shell activation**. Do not commit `.venv/` to Git.

The requirements files list compatible direct-dependency **ranges, not exact locks**. Saved scikit-learn/joblib artifacts may behave differently under another library version. For a snapshot of the original training environment, use its Python executable and run:

```cmd
python -m pip freeze > requirements-lock-windows.txt
```

Review any generated file for local paths before committing it. A Windows lockfile may not work unchanged on Linux. The model manifest includes the package versions recorded when the model bundle was identified.

## 3. Make the trusted trained artifacts available

The service needs these exact files together:

```text
models/provisional/
  tfidf_vectorizer.joblib
  chi2_5000.joblib
  mlp_chi2_5000.pt
  model_artifact_manifest.json
```

The vectorizer converts review text into the training vocabulary, the selector keeps the same 5,000 features, and the MLP uses its saved weights. **`pip install` does not generate model weights.** A public source-code clone without authorized model artifacts cannot run real saved-model predictions; obtain them from the team through a permitted release or reproduce the offline training notebooks. Do not invent a model download link.

Only load **trusted** serialized artifacts. `joblib.load` can execute untrusted code; SHA-256 file integrity by itself does not establish that an artifact is safe. Check source-data and checkpoint redistribution terms before publicly releasing the model or raw Amazon review files.

## 4. Check model integrity before inference

With a matching manifest already supplied, run:

```bash
python -m scripts.model_artifacts verify
```

The verifier checks each saved file's SHA-256 checksum and byte size against `model_artifact_manifest.json`. It also warns when current package versions differ from recorded versions. **This verifies unchanged bytes, not accuracy, calibration or safety.**

For a **new, trusted training run**, after the three model files have been created, record their identity:

```bash
python -m scripts.model_artifacts create
python -m scripts.model_artifacts verify
```

The `create` command writes the manifest with SHA-256 hashes, sizes and current Python/package versions. For truthful original training provenance, run it using that training environment; using a different environment records the different environment's versions.

If a checkpoint is **intentionally replaced**, document the change, then use `create --force` to regenerate the matching manifest. **Never use `create --force` simply to hide a failed integrity check.**

## 5. Test the model without retraining

From the project root:

```bash
python -m unittest discover -s tests -p "test_*.py" -v
python -m scripts.smoke_inference
```

The automated tests verify preprocessing, output schema, repeatability, rejected inputs and API behavior. Some tests use synthetic fixtures/stub services instead of the real model. The **smoke test** loads the trusted real artifacts, verifies their hashes, and checks two familiar positive/negative sentences. These are functionality checks, **not official evaluation metrics**.

To run the manual sample predictions directly:

```bash
python -m backend.ml.sentiment_service
```

The service returns sentiment, numeric label, two softmax scores and model version. Scores are **uncalibrated** and should not be presented as verified confidence. It intentionally does not retrain or change model weights during inference.

### Working Windows Conda example

If the original `reviewwise` environment is already installed, the team has also run these commands from the existing project in VS Code PowerShell:

```powershell
& "$env:USERPROFILE\anaconda3\envs\reviewwise\python.exe" -m scripts.model_artifacts verify
& "$env:USERPROFILE\anaconda3\envs\reviewwise\python.exe" -m unittest discover -s tests -v
& "$env:USERPROFILE\anaconda3\envs\reviewwise\python.exe" -m scripts.smoke_inference
```

The path is only an example of an Anaconda location; other developers must use their own environment path. There is no need to keep Anaconda Prompt running.

## 6. When the trained model changes

A new model must come with a matching, reviewed bundle. Confirm that text normalization, TF-IDF vocabulary, feature selector, network architecture, input size and label mapping match its training run. Update the model version and known regression cases; verify checksums; rerun the tests; then evaluate using the **final frozen product-group train/validation/test protocol**.

The current Chi²-5000 MLP achieved **validation** macro-F1 **0.8892** and accuracy **92.38%**. Language-based eligibility remains unresolved, so the research split is provisional and official held-out testing is still pending. No automated decisions or human-approved tasks are implemented by this inference service.

## Common problems

| Symptom | What to do |
|---|---|
| `No module named torch` | Check `python -c "import sys; print(sys.executable)"`; run with the Python where `requirements.txt` was installed. |
| `conda` is not recognized | Conda is optional here. Use the `.venv` Python executable directly. |
| PowerShell refuses to load `profile.ps1` | This startup warning is separate from saved-model inference. Use the `.venv` interpreter directly without modifying execution policy. |
| Model file is missing | A package installation does not produce model files. Obtain trusted artifacts or retrain offline. |
| SHA-256 mismatch | Stop. Check the source of the files and matching manifest; do not rewrite the manifest merely to make a warning disappear. |
| scikit-learn/pickle incompatibility | Compare versions to the manifest, install a compatible environment and repeat the full tests before distributing a model bundle. |
| Works locally but fails on another OS | Requirements specify ranges, not a portable lockfile. Record exact versions and verify the clean environment before claiming support. |

For HTTP routes, startup and SQLite seeding, continue in [FastAPI Quick Start](../../README.md#4-start-the-application).
