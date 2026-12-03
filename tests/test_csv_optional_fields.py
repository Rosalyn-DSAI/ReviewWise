"""CSV validation and SQLite migration checks using temporary databases."""
import sqlite3
import tempfile
from contextlib import closing
from pathlib import Path
import unittest
from backend.library.csv_import import prepare_csv
from backend.library.scoped_store import ScopedProductLibrary, stable_id, SCOPED_SCHEMA

class CsvTests(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory(); self.addCleanup(self.temp.cleanup)
        self.path=Path(self.temp.name)/'app.sqlite3'
        self.lib=ScopedProductLibrary(self.path); self.lib.initialize()

    def test_optional_fields_and_repeat_import(self):
        scope, products, rows=prepare_csv('product_id,review_text,product_name,review_id,rating,date\nDEMO001,Easy pump,Demo shampoo,MY-1,,2026-11-19\n','New')
        self.assertIsNone(rows[0]['rating']); self.assertEqual(rows[0]['review_id'],'MY-1')
        self.assertIsInstance(rows[0]['timestamp_ms'],int)
        self.lib.import_batch(**scope,products=products,reviews=rows)
        pk=stable_id('P-',scope['dataset_id'],'DEMO001')
        summary=self.lib.scoped_summary(scope['dataset_id'],pk,scope['batch_id'])
        self.assertIsNone(summary['mean_rating']); self.assertEqual(summary['unrated_reviews'],1)
        self.assertEqual(self.lib.get_scoped_product(scope['dataset_id'],pk,scope['batch_id'])['display_name'],'Demo shampoo')
        self.assertFalse(self.lib.import_batch(**scope,products=products,reviews=rows)['created'])

    def test_legacy(self):
        _,_,rows=prepare_csv('parent_asin,text,rating\nDEMO001,Good,5\n','Old')
        self.assertEqual(rows[0]['rating'],5)

    def test_mixed_summary(self):
        scope,products,rows=prepare_csv('product_id,review_text,rating\nDEMO001,Good,5\nDEMO001,Bad,\n','Mixed')
        self.lib.import_batch(**scope,products=products,reviews=rows)
        summary=self.lib.scoped_summary(scope['dataset_id'],stable_id('P-',scope['dataset_id'],'DEMO001'),scope['batch_id'])
        self.assertEqual(summary['mean_rating'],5); self.assertEqual(summary['rated_reviews'],1)

    def test_errors(self):
        cases=[('product_id,review_text,rating\nDEMO001,Good,9\n','rating'),
               ('product_id,review_text,review_id\nDEMO001,Good,R1\nDEMO001,Bad,R1\n','duplicate review_id'),
               ('product_id,review_text\nDEMO001,Good\nDEMO001,Good\n','duplicate product'),
               ('product_id,review_text,date\nDEMO001,Good,invalid\n','Record 1'),
               ('product_id,parent_asin,review_text\nDEMO001,OTHER,Good\n','conflicting')]
        for content,expected in cases:
            with self.subTest(expected=expected),self.assertRaisesRegex(ValueError,expected): prepare_csv(content,'Bad')

    def test_old_schema_migration(self):
        self.path.unlink()
        with sqlite3.connect(self.path) as c:
            c.executescript(SCOPED_SCHEMA.replace('rating INTEGER CHECK','rating INTEGER NOT NULL CHECK'))
            c.execute("INSERT INTO rw_datasets(dataset_id,source_dataset) VALUES ('D','old')")
            c.execute("INSERT INTO rw_batches(batch_id,dataset_id,content_sha256) VALUES ('B','D','hash')")
            c.execute("INSERT INTO rw_products(product_pk,dataset_id,parent_asin,category) VALUES ('P','D','ABC','CSV import')")
            c.execute("INSERT INTO rw_batch_products VALUES ('B','D','P')")
            c.execute("INSERT INTO rw_reviews(review_pk,review_id,dataset_id,product_pk,batch_id,review_text,rating,source_dataset,source_row) VALUES ('R','ID','D','P','B','Good',5,'old',0)")
            c.execute('CREATE TABLE child (rid TEXT REFERENCES rw_reviews(review_pk))')
            c.execute("INSERT INTO child VALUES ('R')")
            before=c.execute('SELECT * FROM rw_reviews').fetchall()
        self.lib.initialize(); self.lib.initialize()
        with closing(self.lib.connect()) as c:
            self.assertEqual(before,[tuple(r) for r in c.execute('SELECT * FROM rw_reviews')])
            self.assertEqual(c.execute('SELECT rid FROM child').fetchone()[0],'R')
            self.assertFalse(c.execute('PRAGMA foreign_key_check').fetchall())
            self.assertEqual(c.execute('PRAGMA quick_check').fetchone()[0],'ok')
            self.assertEqual(next(r[3] for r in c.execute('PRAGMA table_info(rw_reviews)') if r[1]=='rating'),0)
        self.assertEqual(len(list(self.path.parent.glob('*.bak'))),1)

if __name__=='__main__': unittest.main()
