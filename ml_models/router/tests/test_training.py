import tempfile
from pathlib import Path
import unittest
import joblib
import numpy as np

from src.evaluation import metrics
from src.features import FEATURE_COLUMNS
from src.modeling import feature_matrix, positive_probability
from src.splitting import connected_groups, cv_folds, stratified_partition
from src.train import annotate, fit_router, oof_classifier, qualify


def row(i, label='A'):
    return dict(text=f'example unique{i} symptom{i}', label=label, source_id=f's{i}',
                incident_id=f'i{i}', scenario_family=f'f{i}', variant_id=None, workload=None)


def feature(confidence, patterns=1, explicit=True):
    return dict(classifier_label='A', classifier_confidence=confidence, confidence_margin=.1,
                prediction_entropy=.5, n_events=None, n_warnings=None, n_resources=None,
                text_length=20, n_error_patterns=patterns, has_explicit_error=explicit)


class SplittingTests(unittest.TestCase):
    def test_connected_components_and_duplicates(self):
        rows = [row(i) for i in range(5)]
        rows[1]['incident_id'] = rows[0]['incident_id']
        rows[2]['scenario_family'] = rows[1]['scenario_family']
        rows[3]['text'] = rows[2]['text'].upper()
        groups, audit = connected_groups(rows)
        self.assertEqual(len(set(groups[:4])), 1)
        self.assertNotEqual(groups[3], groups[4])
        self.assertEqual(len(audit['exact_pairs']), 1)

    def test_stratified_split_is_reproducible_and_disjoint(self):
        rows = [row(i, 'A' if i % 2 else 'B') for i in range(100)]
        groups = [r['incident_id'] for r in rows]
        assignment, buckets = stratified_partition(rows, groups)
        self.assertEqual((assignment, buckets), stratified_partition(rows, groups))
        self.assertEqual([assignment.count(s) for s in ['train', 'validation', 'test']], [70, 15, 15])
        for a, b in cv_folds([r['label'] for r in rows], groups):
            self.assertFalse(set(a) & set(b))

    def test_missing_metadata_and_answers_quarantined(self):
        rows = [row(i) for i in range(3)]
        rows[1]['scenario_family'] = None
        rows[2]['text'] += '\nFix: adjust config'
        kept, bad = qualify(rows)
        self.assertEqual(len(kept), 1)
        self.assertEqual(len(bad), 2)
        self.assertIsNone(kept[0]['workload'])

    def test_real_oof_group_provenance_on_fixtures(self):
        rows = [row(i, 'A' if i % 2 else 'B') for i in range(40)]
        features = []
        for r in rows:
            r['text'] = ('apple red' if r['label'] == 'A' else 'banana yellow') + ' ' + r['source_id']
            features.append({k: v for k, v in feature(.5).items() if not k.startswith('classifier_') and k not in ('confidence_margin', 'prediction_entropy')})
        records, provenance = oof_classifier(rows, [r['incident_id'] for r in rows], features)
        predicted = []
        for fold in provenance:
            self.assertFalse(set(fold['fit_source_ids']) & set(fold['predict_source_ids']))
            self.assertFalse(set(fold['fit_groups']) & set(fold['predict_groups']))
            predicted += fold['predict_source_ids']
        self.assertEqual(sorted(predicted), sorted(r['source_id'] for r in rows))
        self.assertTrue(all(len(r) == 24 and r['classifier_prediction_mode'] == 'out_of_fold' for r in records))


class ModelTests(unittest.TestCase):
    def test_feature_allowlist_missing_and_reload(self):
        rows = [{**feature(.2 if i % 2 else .95), 'routing_label': i % 2 == 0} for i in range(40)]
        model, columns, _ = fit_router(rows)
        self.assertNotIn('n_resources', columns)
        self.assertNotIn('routing_label', columns)
        unseen = [{**feature(.9), 'classifier_label': 'UNSEEN'}]
        original = positive_probability(model, feature_matrix(unseen, columns))
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory)/'model.pkl'
            joblib.dump(model, path)
            restored = joblib.load(path)
            np.testing.assert_allclose(original, positive_probability(restored, feature_matrix(unseen, columns)))
        with self.assertRaises(ValueError):
            feature_matrix(rows, ['label'])

    def test_one_class_rejected(self):
        with self.assertRaisesRegex(ValueError, 'one target class'):
            fit_router([{**feature(.2), 'routing_label': 0} for _ in range(10)])

    def test_metrics_undefined_and_confusion(self):
        report = metrics([0, 0, 1, 1], [.1, .9, .7, .95])
        self.assertEqual([report[k] for k in ['tn', 'fp', 'fn', 'tp']], [1, 1, 1, 1])
        self.assertEqual(report['precision_cheap'], .5)
        self.assertIsNone(metrics([0, 1], [.1, .1])['precision_cheap'])
        self.assertIsNone(metrics([0, 0], [.1, .9])['roc_auc'])


if __name__ == '__main__':
    unittest.main()
