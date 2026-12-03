# Documentation 

Start with the [project README](../README.md) for installation, API configuration, startup, and the complete user workflow.

| Guide | Purpose |
|---|---|
| [Package Validation](PACKAGE_VALIDATION.md) | Checks performed during packaging and their limits |
| [Acceptance Testing](ACCEPTANCE_TESTING.md) | Step-by-step local workflow, boundaries, optional Gemini, and result log |
| [Interface Design](INTERFACE_DESIGN.md) | Colors, layout, local assets, and responsive behavior |
| [Evidence Review Policy](EVIDENCE_REVIEW_POLICY.md) | Submission locking, historical access, and fixed task evidence |
| [User Guide](USER_GUIDE.md) | Pages, review fields, CSV imports, AI prefill, approvals, and tasks |
| [Configuration](CONFIGURATION.md) | Environment variables, Gemini credentials, ports, and database selection |
| [Architecture](ARCHITECTURE.md) | Components, graph boundaries, persistence, and key modules |
| [Data and Models](DATA_AND_MODELS.md) | Source sample, saved artifacts, experiments, evaluations, and database creation |
| [Development](DEVELOPMENT.md) | Dependencies, tests, scripts, notebooks, and API development |
| [Maintenance](MAINTENANCE.md) | Backups, recovery, dependencies, and static checksums |
| [Testing and Status](PROJECT_STATUS.md) | Implemented behavior, available evidence, limitations, and open validation items |

The `reference/` directory contains detailed saved-model, keyword-retrieval, and recorded retrieval-evaluation references. Current endpoint definitions remain authoritative in source code and Swagger.

## Recorded AI checks

- [Manual AI test record](../evaluation/ai_checks/manual_test_record.md)
- [Saved provenance response](../evaluation/ai_checks/AI-01_saved_report.json)
