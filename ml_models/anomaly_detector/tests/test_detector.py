"""Synthetic unit fixtures only; no research dataset or model artifacts."""
import unittest
import numpy as np
from src.detector import Detector, matrix, select_threshold


class FoundationTests(unittest.TestCase):
    def test_schema_guards(self):
        for values, names in [([[1]], ['timestamp']), ([[np.nan]], ['cpu']),
                              ([[1, 2]], ['cpu', 'cpu']), ([[1]], ['cpu', 'memory'])]:
            with self.assertRaises(ValueError):
                matrix(values, names)

    def test_unfitted_and_normal_confirmation(self):
        detector = Detector()
        with self.assertRaises(ValueError):
            detector.score([[1]], ['cpu'])
        with self.assertRaises(ValueError):
            detector.fit_normal([[1]], ['cpu'])

    def test_exact_boundary_and_constraints(self):
        report = select_threshold([.1, .2, .8, .9], [0, 0, 1, 1])
        self.assertEqual(report['threshold'], .2)
        self.assertEqual(report['selected']['recall'], 1.)
        self.assertEqual(report['selected']['fpr'], 0.)
        self.assertEqual(report['candidates'][-1]['tp'], 0)
        failed = select_threshold([.5, .5], [0, 1])
        self.assertEqual(failed['status'], 'targets_not_met')
        self.assertIsNone(failed['threshold'])

    def test_unknown_and_single_class_rejected(self):
        for labels in ([0, None], [0, 0]):
            with self.assertRaises(ValueError):
                select_threshold([.1, .2], labels)

    def test_score_direction_and_order_without_training(self):
        class Stub:
            def score_samples(self, x):
                return np.array([-.4, -.7])
        detector = Detector()
        detector.model, detector.feature_names, detector.threshold = Stub(), ('cpu',), .4
        result = detector.predict([[1], [2]], ['cpu'])
        np.testing.assert_array_equal(result['is_anomaly'], [False, True])
        with self.assertRaises(ValueError):
            detector.score([[1]], ['memory'])


if __name__ == '__main__':
    unittest.main()
