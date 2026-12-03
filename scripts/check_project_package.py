"""Read-only release checks. Standard library only; no model loading or API calls. 

Run before launching the application: python -m scripts.check_project_package
The mutable live database is deliberately excluded from the release checksum file.
"""
from __future__ import annotations
import ast
import hashlib
import json
from pathlib import Path
import sqlite3
import sys

ROOT = Path(__file__).resolve().parents[1]


def sha256(path):
    result = hashlib.sha256()
    with path.open('rb') as source:
        for block in iter(lambda: source.read(1024 * 1024), b''):
            result.update(block)
    return result.hexdigest()


def main():
    errors = []
    count = 0
    for directory in ('backend', 'frontend', 'scripts', 'tests'):
        for path in (ROOT / directory).rglob('*.py'):
            if '__pycache__' in path.parts:
                continue
            count += 1
            try:
                ast.parse(path.read_text(encoding='utf-8-sig'), filename=str(path))
            except (SyntaxError, UnicodeError) as error:
                errors.append(f'Python syntax: {path.relative_to(ROOT)}: {error}')
    print(f'Python source syntax checked: {count} files (not executed).')

    manifest = ROOT / 'models/provisional/model_artifact_manifest.json'
    try:
        model = json.loads(manifest.read_text(encoding='utf-8-sig'))
        for filename, expected in model['artifacts'].items():
            path = manifest.parent / filename
            if not path.is_file() or sha256(path) != expected['sha256']:
                errors.append(f'Model artifact mismatch: {filename}')
        print('Saved-model manifest checked; no serialized models were loaded.')
    except (OSError, ValueError, KeyError) as error:
        errors.append(f'Model manifest: {error}')

    checksums = ROOT / 'config/package_checksums.sha256'
    try:
        checked = 0
        for line in checksums.read_text(encoding='utf-8').splitlines():
            if not line or line.startswith('#'):
                continue
            expected, relative = line.split('  ', 1)
            path = ROOT / relative
            if not path.is_file() or sha256(path) != expected:
                errors.append(f'Package file changed or missing: {relative}')
            checked += 1
        print(f'Package checksum entries checked: {checked}.')
    except (OSError, ValueError) as error:
        errors.append(f'Package checksums: {error}')

    database = ROOT / 'data/application/reviewwise.sqlite3'
    try:
        # Inspect exactly the bundled database, not REVIEWWISE_DB_PATH overrides.
        with sqlite3.connect(database.resolve().as_uri() + '?mode=ro', uri=True) as connection:
            if connection.execute('PRAGMA quick_check').fetchone()[0] != 'ok':
                errors.append('SQLite quick_check did not return ok')
            if connection.execute('PRAGMA foreign_key_check').fetchone():
                errors.append('SQLite foreign key check failed')
            for table in ('rw_reviews', 'rw_investigations', 'rw_evidence_reviews', 'rw_tasks', 'rw_ai_review_drafts'):
                value = connection.execute(f'SELECT COUNT(*) FROM {table}').fetchone()[0]
                print(f'{table}: {value}')
        print('SQLite opened read-only. Live database hash is excluded because application use changes it.')
    except sqlite3.Error as error:
        errors.append(f'SQLite: {error}')

    for path in (ROOT / 'notebooks').glob('*.ipynb'):
        try:
            notebook = json.loads(path.read_text(encoding='utf-8-sig'))
            if 'cells' not in notebook:
                errors.append(f'Notebook cells missing: {path.name}')
        except (OSError, ValueError) as error:
            errors.append(f'Notebook {path.name}: {error}')

    if errors:
        for error in errors:
            print('FAIL:', error, file=sys.stderr)
        return 1
    print('PASS: package structure, source syntax, checksums and SQLite integrity.')
    print('This is not a model accuracy test, browser acceptance test, or Gemini reliability evaluation.')
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
