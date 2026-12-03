"""Create/verify SHA-256 provenance for ReviewWise's trusted model bundle.

Run from repository root:
    python -m scripts.model_artifacts create
    python -m scripts.model_artifacts verify

Does not load serialized Python objects or modify trained artifacts.
"""

from __future__ import annotations

import argparse
import hashlib
from importlib.metadata import PackageNotFoundError, version
import json
from pathlib import Path
import sys

MODEL_DIR = Path(__file__).resolve().parents[1] / "models" / "provisional"
ARTIFACT_NAMES = (
    "tfidf_vectorizer.joblib",
    "chi2_5000.joblib",
    "mlp_chi2_5000.pt",
)
MANIFEST_NAME = "model_artifact_manifest.json"
PACKAGES = ("torch", "scikit-learn", "joblib", "numpy", "scipy")


def sha256_file(file_path: Path) -> str:
    digest = hashlib.sha256()
    with file_path.open("rb") as source:
        for chunk in iter(lambda: source.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def package_versions() -> dict[str, str]:
    versions = {}
    for package in PACKAGES:
        try:
            versions[package] = version(package)
        except PackageNotFoundError:
            versions[package] = "not installed"
    return versions


def require_artifacts() -> None:
    missing = [str(MODEL_DIR / name) for name in ARTIFACT_NAMES
               if not (MODEL_DIR / name).is_file()]
    if missing:
        raise FileNotFoundError(
            "Missing saved model artifacts:\n  " + "\n  ".join(missing)
            + "\nCopy the trusted trained artifacts into models/provisional/ "
            "before generating or checking a manifest."
        )


def create_manifest(force: bool = False) -> Path:
    require_artifacts()
    target = MODEL_DIR / MANIFEST_NAME
    if target.exists() and not force:
        raise FileExistsError(
            f"{target} already exists. Use 'create --force' only after an "
            "intentional model update."
        )
    manifest = {
        "schema_version": 1,
        "model_id": "provisional-mlp-chi2-5000",
        "status": "provisional_validation_model",
        "python_version": ".".join(map(str, sys.version_info[:3])),
        "package_versions": package_versions(),
        "artifacts": {
            name: {
                "bytes": (MODEL_DIR / name).stat().st_size,
                "sha256": sha256_file(MODEL_DIR / name),
            }
            for name in ARTIFACT_NAMES
        },
    }
    target.write_text(json.dumps(manifest, indent=2) + "\n", encoding="utf-8")
    return target


def verify_manifest() -> None:
    require_artifacts()
    path = MODEL_DIR / MANIFEST_NAME
    if not path.is_file():
        raise FileNotFoundError(
            f"No artifact manifest at {path}. Run 'python -m "
            "scripts.model_artifacts create' on the original trusted files."
        )
    manifest = json.loads(path.read_text(encoding="utf-8"))
    if manifest.get("schema_version") != 1:
        raise ValueError("Unsupported manifest schema version")
    expected = manifest.get("artifacts", {})
    if set(expected) != set(ARTIFACT_NAMES):
        raise ValueError("Manifest file list does not match required artifacts")
    for name in ARTIFACT_NAMES:
        file_path = MODEL_DIR / name
        entry = expected[name]
        if (file_path.stat().st_size != entry["bytes"] or
                sha256_file(file_path) != entry["sha256"]):
            raise ValueError(f"Integrity check failed for: {name}")
    print("PASS: all three saved model artifacts match SHA-256 manifest.")
    actual = package_versions()
    for package, recorded in manifest.get("package_versions", {}).items():
        if actual.get(package) != recorded:
            print(f"WARNING: {package}: trained with {recorded}, current "
                  f"environment has {actual.get(package, 'not installed')}.")
    print("The SHA-256 check verifies unchanged files, not model accuracy or safety.")


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action", choices=("create", "verify"))
    parser.add_argument("--force", action="store_true",
                        help="Allow manifest replacement after deliberate artifact update")
    args = parser.parse_args()
    try:
        if args.action == "create":
            print("Created:", create_manifest(force=args.force))
        else:
            verify_manifest()
        return 0
    except (OSError, ValueError, KeyError) as error:
        print(f"ERROR: {error}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
