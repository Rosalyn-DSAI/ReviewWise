# Read-only evidence reviews

Submitted evidence reviews cannot be edited, updated, or deleted.
Before submission, check all assessments, source excerpts, rationale and final answer.
After submission, the report and its task references remain fixed.

Existing historical versions from earlier releases remain readable; no records
are removed or rewritten. The API rejects any additional review for an already
reviewed investigation, including requests from older frontend versions.
Identical successful submissions retried with the original idempotency key
still return the original saved report without creating another record.

For a genuinely new assessment, explicitly create a new investigation. Review
any duplicate warning before proceeding; this does not replace the old record
or change an existing task.

