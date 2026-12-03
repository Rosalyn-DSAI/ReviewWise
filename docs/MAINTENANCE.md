# Maintenance

## Preserve application state

The active database is `data/application/reviewwise.sqlite3` unless the backend receives an explicit override. It stores library records, investigations, human reviews, AI drafts, approvals, tasks, and progress history.

Keep backups separate from the live database. Files in `backups/` are recovery snapshots and are not loaded automatically.

## Offline backup

Stop both application processes before copying the database:

```powershell
$backupStamp = Get-Date -Format "yyyyMMdd-HHmmss"
Copy-Item data/application/reviewwise.sqlite3 "backups/reviewwise-$backupStamp.sqlite3.bak"
```

This copies the default database. If `REVIEWWISE_DB_PATH` selects another file, back up that actual file instead. For a running database using WAL, use SQLite's backup interface rather than copying only the main file and overlooking pending WAL state.

## Restore a backup

1. Stop the backend and frontend.
2. Keep a separate copy of the current active database before restoring anything.
3. Copy the chosen recovery snapshot to the active database path.
4. Confirm the backend database-path setting, restart the application, and inspect the restored records.

Restoring a snapshot also restores its older application state; records created afterward will not be present. Never restore an older backup merely to open the application normally.

## Dependencies

Keep a working environment when possible. Recreate `.venv` on another machine instead of copying Windows virtual-environment files. Use the requirement groups and recorded version constraints documented in the README.

Models serialized with scikit-learn/joblib depend on compatible library versions. Do not refit a vectorizer or retrain the classifier to conceal an artifact-loading mismatch.

## Integrity checks

```powershell
& .\.venv\Scripts\python.exe -m scripts.check_project_package
& .\.venv\Scripts\python.exe -m scripts.model_artifacts verify
```

`config/package_checksums.sha256` covers static project files, including data/model/evaluation artifacts and recovery files present when checksums were produced. It excludes itself and the mutable active database. Normal database use can change row counts without indicating corruption.

A deliberate code or documentation edit changes its recorded checksum; review the edit rather than assuming it is corruption. After an authorized release update, regenerate the static checksum list if distributing a new baseline. Runtime-generated caches and a newly created `.venv` are not static release entries.

Do not recreate the model-artifact manifest merely to silence an unexpected checksum mismatch. Verify the trusted artifact source first.

## Credentials and shared files

Read Gemini credentials from the backend environment. `.env.example` is a placeholder reference and does not enable automatic file loading. Do not include real credentials when exporting code, logs, or screenshots.

Source review text, saved predictions, split assignments, model checkpoints, and existing evaluation documents should retain their original content during routine documentation maintenance. Application documentation and labels are English; original datasets may contain multiple languages.
