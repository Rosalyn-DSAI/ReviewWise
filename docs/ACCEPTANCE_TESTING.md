# Acceptance Testing

This checklist records application behavior, separately from saved model evaluation.
Do not retrain models or rerun the final held-out evaluation for this checklist.
Record observed results, failures, screenshots and record IDs; do not mark expected
results as observed results.

## 1. Environment and automated checks
Run from the project root:
```powershell
& .\.venv\Scripts\python.exe -m pip check
& .\.venv\Scripts\python.exe -m scripts.check_project_package
& .\.venv\Scripts\python.exe -m scripts.model_artifacts verify
& .\.venv\Scripts\python.exe -m scripts.smoke_inference
& .\.venv\Scripts\python.exe -m unittest discover -s tests -v
```
Expect no dependency conflicts, passing checks and unittest OK.
Hash verification establishes unchanged files, not model accuracy.

## 2. Test database
Stop the backend. To keep test writes separate from the supplied records, create a
new database copy using SQLite backup. Choose an unused destination:
```powershell
& .\.venv\Scripts\python.exe -c "import sqlite3; from pathlib import Path; p=Path('data/application/acceptance.sqlite3'); assert not p.exists(), 'Choose a new test filename'; a=sqlite3.connect('data/application/reviewwise.sqlite3'); b=sqlite3.connect(p); a.backup(b); b.close(); a.close()"
$env:REVIEWWISE_DB_PATH = Join-Path (Get-Location) "data\application\acceptance.sqlite3"
```
Set this in the backend terminal before startup. Do not overwrite an existing test
database. Use README startup commands for the backend and frontend.
After testing, stop the backend, remove Env:REVIEWWISE_DB_PATH and restart it to
return to the default database. This does not delete test results.

## 3. Local workflow
1. Leave Gemini matching unselected and do not request an AI draft.
2. Click all five top navigation buttons and sidebar entries. Check synchronized
   selection, readable notices and sensible layout at narrower window widths.
3. Import examples/acceptance_reviews.csv using source name Acceptance Test.
   Inspect preview (3 reviews, 2 products) and explicitly confirm.
4. Select Acceptance Test Shampoo in the imported batch. Expect 2 source reviews.
5. Analyze product sentiment. Check totals, positive/negative colors, filters,
   analysis details and current-product scope. Record actual predictions.
6. Investigate pump, first without and then with sentiment. Expect 2 searched,
   matched and returned reviews for this fixture.
7. Save for review. If duplicates exist, inspect them before deliberately creating
   a new investigation. Record its I- identifier.
8. Manually assess each source. Mark the first pump experience favorable and the
   second unfavorable, with relevant source excerpts copied exactly from the page.
   Explain the sample limits. Use sufficient only for a supported scoped answer.
9. Submit after reading the finality warning. Expect a saved read-only report,
   with no edit or update button. Refresh and reopen to verify persistence.
10. Save a task proposal, recording TP-. Before approval it must not appear as a
    newly approved task. Accept explicitly and record T-.
11. In My Tasks, start work, add a separate note and complete the task. Verify
    creation, status-change, note and completion history. Include completed tasks
    in the search/filter to locate the finished record.
12. Reopen the investigation from history. Check product and question context.
    Restart both servers with the same test database and check saved records.
    Dashboard predictions may need rerunning because they are session state.

## 4. Boundaries and alternative decisions
- Repeat pump and how about pump in the same scope. Check local duplicate/related
  suggestions and opening an existing investigation.
- Investigate battery in the shampoo fixture: no matching evidence is expected.
  Submit an insufficient review if appropriate; task suggestions must be blocked.
- Try an invented excerpt: submission must be rejected without saving a review.
- Preview CSV with rating 6: validation must reject it without importing.
- Investigate pump for the conditioner: shampoo evidence must not appear.
- Use separate investigations to test Edit and accept and Decline. Edited task
  content must match the accepted edits; declining must create no task.
- An additional review submission for an already reviewed investigation must be
  rejected. An identical retry with its original idempotency key returns the same
  saved record. The automated tests cover this API behavior.

## 5. Optional Gemini
Set GEMINI_API_KEY in the backend terminal as documented in README and restart.
Use a new unreviewed investigation for each draft case.
1. Generate a draft. Check source IDs, exact excerpts and support for each claim.
2. Generation alone must not submit a review or approve a task.
3. Prefill optionally; existing manually entered fields must remain intact.
4. Inspect and correct all fields before submission. Check recorded draft model,
   timestamp and prefill provenance afterward.
5. Test optional semantic duplicate comparison separately from evidence retrieval.
6. Stop the backend, remove the process API key and restart. Confirm manual
   review remains usable and unavailable AI requests show a recoverable message.
Record actual provider errors and elapsed times. No live-provider reliability or
free quota guarantee is implied.

## Result log
| Case | Expected | Observed | Pass / Fail / Not run | Evidence |
|---|---|---|---|---|
| Environment and automated tests | Checks pass | | | |
| Navigation and contrast | Both menus synchronize | | | |
| CSV and scope | Correct preview and isolation | | | |
| Sentiment | Consistent totals and labels | | | |
| Investigation and duplicates | Scoped evidence and record lookup | | | |
| Review submission | Validated, final and read-only | | | |
| Approval branches | Explicit approval only | | | |
| Tasks and history | Correct state changes and notes | | | |
| Restart recovery | Saved records persist | | | |
| Optional Gemini | Checked draft, optional prefill, manual fallback | | | |
