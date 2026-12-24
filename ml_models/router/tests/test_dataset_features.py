import math
import unittest
from src.features import classifier_features, extract_text_features, event_counts, resource_count
from src.labeling import generate_routing_label


class LabelTests(unittest.TestCase):
    def test_three_conditions(self):
        for confidence, count, explicit, expected in [
            (.95, 1, True, 1), (.8, 1, True, 1), (.799, 1, True, 0),
            (.98, 2, True, 0), (.96, 1, False, 0), (.9, 0, False, 0),
            (None, 1, True, 0), (math.nan, 1, True, 0), (True, 1, True, 0),
            (.9, True, True, 0), (.9, 1, 1, 0),
        ]:
            with self.subTest(confidence=confidence, count=count, explicit=explicit):
                self.assertEqual(generate_routing_label(dict(classifier_confidence=confidence,
                    n_error_patterns=count, has_explicit_error=explicit))[0], expected)

    def test_invariant(self):
        with self.assertRaises(ValueError):
            generate_routing_label(dict(classifier_confidence=.9, n_error_patterns=0, has_explicit_error=True))

    def test_approved_half_confidence_comparison(self):
        sample = dict(classifier_confidence=.5, n_error_patterns=1, has_explicit_error=True)
        self.assertEqual(generate_routing_label(sample)[0], 0)
        self.assertEqual(generate_routing_label(sample, .5)[0], 1)
        sample['classifier_confidence'] = .499999
        self.assertEqual(generate_routing_label(sample, .5)[0], 0)

    def test_all_reasons(self):
        self.assertEqual(len(generate_routing_label(dict(classifier_confidence=.1,
            n_error_patterns=2, has_explicit_error=False))[1]), 3)


class FeatureTests(unittest.TestCase):
    def test_pattern_overlap_and_repeat(self):
        for text, n, explicit in [
            ('Reason: OOMKilled\n' * 10, 1, True),
            ('CrashLoopBackOff Pending ImagePullBackOff', 0, False),
            ('Warning FailedMount secret "x" not found', 1, True),
            ('Warning FailedScheduling 0/2 nodes: Insufficient memory', 1, True),
            ('Reason: OOMKilled\nconfigmap "x" not found', 2, True),
            ('MemoryPressure=False\nExit Code: 137', 0, False),
            ('MemoryPressure True', 1, True),
            ('Readiness probe failed: timeout', 1, False),
            ('Readiness probe failed: HTTP probe failed with statuscode: 503', 1, True),
            ('Connection refused', 0, False),
        ]:
            with self.subTest(text=text):
                features, _ = extract_text_features(text)
                self.assertEqual((features['n_error_patterns'], features['has_explicit_error']), (n, explicit))

    def test_post_route_quarantine(self):
        with self.assertRaisesRegex(ValueError, 'POST_ROUTE'):
            extract_text_features('Reason: OOMKilled\nFix: increase memory')

    def test_event_null_zero_records(self):
        self.assertEqual(event_counts('Reason: OOMKilled'), (None, None))
        self.assertEqual(event_counts('Events: <none>'), (0, 0))
        self.assertEqual(event_counts('Events:\n  Type Reason Age From Message\n  Warning Failed 2m kubelet error (x12 over 1h)\n    continuation\n  Normal Started 1m kubelet ok'), (2, 1))
        self.assertEqual(event_counts('Events: unknown format'), (None, None))

    def test_resource_dedup(self):
        block = 'Kind: Pod\nNamespace: default\nName: app'
        self.assertEqual(resource_count(block + '\n\n' + block), 1)
        self.assertIsNone(resource_count('Name: app'))

    def test_probabilities(self):
        f = classifier_features(['z', 'a'], [.2, .8])
        self.assertEqual(f['classifier_label'], 'a')
        self.assertAlmostEqual(f['confidence_margin'], .6)
        self.assertAlmostEqual(classifier_features(['a', 'b'], [.5, .5])['prediction_entropy'], 1)
        for p in [[.2, .9], [float('nan'), .2], [-.1, 1.1]]:
            with self.assertRaises(ValueError):
                classifier_features(['a', 'b'], p)


if __name__ == '__main__':
    unittest.main()
