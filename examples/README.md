# CSV Examples 

Upload these UTF-8 CSV files through Import reviews from CSV, preview them, and explicitly confirm valid imports.

| File | Expected behavior |
|---|---|
| [csv_new_optional.csv](csv_new_optional.csv) | Current columns: two reviews for one product; one rating is missing |
| [csv_legacy.csv](csv_legacy.csv) | Legacy parent_asin/text/rating compatibility |
| [csv_invalid.csv](csv_invalid.csv) | Reject an invalid rating and empty review body with record-level messages |
| [csv_duplicates.csv](csv_duplicates.csv) | Reject duplicate review IDs |

Use distinct descriptive source names when creating test sources. The included application database already contains CSV test batches. Reconfirming identical file content under the same source should not create another batch.

These files demonstrate application import behavior, not additional model training. See the [User Guide](../docs/USER_GUIDE.md) for column definitions and duplicate rules.
