import tempfile
import unittest
import numpy as np
from src.predict import predict, route_features


class FakeRouter:
    classes_ = np.array([0, 1])

    def __init__(self, score):
        self.score = score

    def predict_proba(self, matrix):
        return np.array([[1 - self.score, self.score] for _ in matrix])


class InferenceTests(unittest.TestCase):
    def test_rule_and_guard(self):
        features = dict(classifier_confidence=.9, n_error_patterns=1, has_explicit_error=True)
        self.assertEqual(route_features(features)['model_tier'], 'cheap')
        self.assertEqual(route_features(features, FakeRouter(.8), list(features), mode='ml')['model_tier'], 'cheap')
        self.assertEqual(route_features(features, FakeRouter(.799), list(features), mode='ml')['model_tier'], 'strong')
        features['n_error_patterns'] = 2
        self.assertEqual(route_features(features, FakeRouter(.99), list(features), mode='guarded_ml')['model_tier'], 'strong')

    def test_invalid_and_missing(self):
        self.assertEqual(route_features({})['model_tier'], 'strong')
        with tempfile.TemporaryDirectory() as directory:
            self.assertEqual(predict('Reason: OOMKilled', directory)['model_tier'], 'strong')
        with self.assertRaises(ValueError):
            route_features({}, threshold=float('nan'))

    def test_label_and_router_thresholds_are_separate(self):
        features = dict(classifier_confidence=.6, n_error_patterns=1, has_explicit_error=True)
        self.assertEqual(route_features(features, FakeRouter(.9), list(features), threshold=.8,
                                        mode='guarded_ml', label_threshold=.5)['model_tier'], 'cheap')
        self.assertEqual(route_features(features, FakeRouter(.9), list(features), threshold=.8,
                                        mode='guarded_ml', label_threshold=.8)['model_tier'], 'strong')


if __name__ == '__main__':
    unittest.main()
