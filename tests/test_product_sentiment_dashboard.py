"""Targeted SQLite tests; no external API, training, or model dependencies."""
from pathlib import Path
import tempfile
import unittest
from backend.library.scoped_store import ScopedProductLibrary, stable_id
from backend.library.product_sentiment import analyze_product


class FakeModel:
    def __init__(self):
        self.seen = []

    def predict(self, text):
        self.seen.append(text)
        if text == '123':
            raise ValueError('No alphabetic text')
        label = 'negative' if text == 'bad' else 'positive'
        return {'sentiment': label, 'model_version': 'fake-test-model'}


class DashboardTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.library = ScopedProductLibrary(Path(self.temp.name) / 'test.sqlite3')
        self.library.initialize()
        products = [{'parent_asin': 'PUMP', 'product_title': None,
                     'category': 'Beauty', 'created_at': None}]
        def rows(texts):
            return [{'review_id': str(i), 'parent_asin': 'PUMP', 'asin': 'PUMP',
                     'review_title': '', 'review_text': text, 'rating': 5,
                     'helpful_vote': 0, 'verified_purchase': 0, 'timestamp_ms': 0,
                     'source_dataset': 'test', 'source_row': i}
                    for i, text in enumerate(texts)]
        self.library.import_batch('D', 'B1', 'test', products, rows(['good', 'bad', '123']))
        self.library.import_batch('D', 'B2', 'test', products, rows(['other batch']))
        self.pk = stable_id('P-', 'D', 'PUMP')

    def test_counts_failures_scope_and_no_writes(self):
        before = self.library.get_scoped_reviews('D', self.pk, 'B1')
        model = FakeModel()
        result = analyze_product(self.library, model, 'D', self.pk, 'B1')
        self.assertEqual(result['counts'], {'positive': 1, 'negative': 1})
        self.assertEqual(result['percentages'], {'positive': 50.0, 'negative': 50.0})
        self.assertEqual(result['total_reviews'], 3)
        self.assertEqual(result['failed_reviews'], 1)
        self.assertNotIn('other batch', model.seen)
        self.assertEqual(before, self.library.get_scoped_reviews('D', self.pk, 'B1'))

    def test_invalid_scope_never_predicts(self):
        model = FakeModel()
        with self.assertRaises(LookupError):
            analyze_product(self.library, model, 'WRONG', self.pk, 'B1')
        self.assertEqual(model.seen, [])

    def test_all_failed_no_division_by_zero(self):
        class InvalidModel:
            def predict(self, text):
                raise ValueError('Invalid')
        result = analyze_product(self.library, InvalidModel(), 'D', self.pk, 'B1')
        self.assertEqual(result['analyzed_reviews'], 0)
        self.assertEqual(result['failed_reviews'], 3)
        self.assertEqual(result['percentages'], {'positive': 0.0, 'negative': 0.0})


if __name__ == '__main__':
    unittest.main()
