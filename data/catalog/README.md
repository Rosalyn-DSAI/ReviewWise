# Product catalog titles 

The Amazon review sample contains parent ASINs and review headlines. Add a catalog title only after confirming that the source identifies the same parent ASIN and product.

Create a UTF-8 CSV with the following headers and one verified product per row:

```csv
parent_asin,product_title,source_url
```

Run this from the project root. Use the dataset ID returned by `GET /datasets`.

```powershell
& .\.venv\Scripts\python.exe -m scripts.import_catalog_titles --dataset-id D-all-beauty-expanded --source data/catalog/product_titles.csv
```

The importer records the submitted title and HTTPS source URL. Verification is the contributor's responsibility. The product selector displays the catalog name and ASIN, and the Product Library links to the source. Imported titles apply only within the specified dataset and preserve review content and batch identities.
