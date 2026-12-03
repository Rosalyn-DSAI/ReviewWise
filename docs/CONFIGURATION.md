# Configuration

## Environment variables

| Name | Read by | Default |
|---|---|---|
| `REVIEWWISE_API_URL` | `frontend/app.py` | `http://127.0.0.1:8000` |
| `REVIEWWISE_DB_PATH` | `backend/library/store.py` | `data/application/reviewwise.sqlite3`, resolved from the project root |
| `GEMINI_API_KEY` | Backend Gemini request function | Unset; optional AI requests fail while manual review remains available |

The application does not automatically read `.env`. `.env.example` is a reference for supported names, not an active configuration loader. Ports are command-line options. The Gemini model is a source-code constant, not a configurable environment variable.

## Gemini credentials

Set a temporary key in the backend PowerShell terminal:

```powershell
$key = Read-Host "Paste your Gemini API key" -AsSecureString
$env:GEMINI_API_KEY = [System.Net.NetworkCredential]::new("", $key).Password
Remove-Variable key
```

Optionally persist the current value for newly opened terminals:

```powershell
[System.Environment]::SetEnvironmentVariable("GEMINI_API_KEY", $env:GEMINI_API_KEY, "User")
```

Inspect only its presence:

```powershell
[bool]$env:GEMINI_API_KEY
```

Restart the backend after setting or changing its environment. The frontend does not need the credential. A variable set in one terminal does not update an unrelated running process.

The configured model and endpoint are in `backend/investigations/gemini_summary.py`:

```text
Model: gemini-3.5-flash-lite
Endpoint: https://generativelanguage.googleapis.com/v1beta/models/gemini-3.5-flash-lite:generateContent
Header: x-goog-api-key
```

The transport uses Python's standard HTTP libraries rather than a required Gemini SDK. Evidence drafting sends the saved question and up to five truncated review inputs to Google. Similar-question comparison sends question texts separately. Do not send content to the provider unless that AI action is appropriate for the data.

The project does not provide a continuously polled connection-status indicator. Use a deliberate draft-generation request or the optional direct request documented in the README to check live access. A free-tier configuration is controlled by the provider account, not enforced by the application.

For Linux/macOS, set a process variable before starting the backend. To avoid printing the value in command history:

```bash
read -r -s -p "Gemini API key: " GEMINI_API_KEY
printf '\n'
export GEMINI_API_KEY
./.venv/bin/python -m uvicorn backend.main:app --host 127.0.0.1 --port 8000
```

## Local-only operation

No key is needed for local sentiment inference, keyword retrieval, manual evidence review, or task management. Leave Gemini matching unselected and do not request a draft.

To test an unavailable-key condition, stop the backend and remove the process variable:

```powershell
Remove-Item Env:GEMINI_API_KEY -ErrorAction SilentlyContinue
```

Start the backend again in that terminal. This does not remove a persisted user-level value; a newly opened terminal can inherit it again.

## Ports

Change the backend port and frontend API URL together:

```powershell
# Backend terminal
& .\.venv\Scripts\python.exe -m uvicorn backend.main:app --host 127.0.0.1 --port 8001
```

```powershell
# Frontend terminal
$env:REVIEWWISE_API_URL = "http://127.0.0.1:8001"
& .\.venv\Scripts\python.exe -m streamlit run frontend/app.py --server.address 127.0.0.1 --server.port 8501
```

Change `--server.port` to select a different frontend port. If the default port is occupied by an existing ReviewWise process, stop the old process before starting another copy.

## Database selection

Use an absolute path for an alternative database:

```powershell
$env:REVIEWWISE_DB_PATH = "C:\path\to\reviewwise.sqlite3"
```

Set this in the backend terminal. A new path can result in an empty library rather than the expected saved records. CLI import tools also accept explicit `--db` paths; do not assume every tool uses the process override.

For a separate database, follow [Data and Models](DATA_AND_MODELS.md#construct-a-separate-database). For backup and recovery, see [Maintenance](MAINTENANCE.md).
