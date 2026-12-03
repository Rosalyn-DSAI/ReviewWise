# Package Validation

## Current release organization checks

- Removed the uploaded virtual environment and Python bytecode caches.
- Preserved application source, model artifacts, datasets, active SQLite database,
  historical recovery backup and existing evaluation evidence byte-for-byte.
- Retained the four operator-run AI check records and saved AI-01 API response.
- Updated README, documentation index and project status to link those records.
- Parsed all 51 Python source files without executing them.
- Verified active model hashes, static package checksums, notebook JSON,
  read-only SQLite integrity and local Markdown file links.
- Scanned text files for Google API key signatures; none were found.

## Previously recorded validation

An earlier packaging run recorded 108 targeted tests passing with unavailable
model dependencies substituted. This is historical evidence, not a fresh test
run of this release or successful real-model inference. The project operator
subsequently recorded four targeted live-environment AI checks; their scope and
results are in [Testing and Status](PROJECT_STATUS.md).

## Validation boundaries

Organization checks do not establish a clean Windows installation, full real-model
unittest coverage, general Gemini accuracy, latency, timeout behavior or quota
handling. No new model training, held-out evaluation or external API request was
performed during this organization. Existing test results are retained.

Use the README commands for installation, pip check, saved-model smoke inference
and automated tests on the target machine. Do not tune the model on held-out
results or rerun its evaluation as a startup step.

## English-language scope

Application interface text, setup instructions and project guides are English.
Original reviews, research source data and stored user records remain unchanged
and can contain other languages.
