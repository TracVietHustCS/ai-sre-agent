import unittest

from src.evidence_router import evidence_routing, proxy_metrics


class EvidenceRouterTests(unittest.TestCase):
    def test_formula_and_direction(self):
        sample = {'classifier_confidence': .35, 'confidence_margin': .2,
                  'has_explicit_error': True, 'n_error_patterns': 1}
        result = evidence_routing(sample)
        self.assertAlmostEqual(result['evidence_score'], .7175)
        self.assertAlmostEqual(result['risk_score'], .2825)
        self.assertEqual(result['model_tier'], 'cheap')
        self.assertEqual(result['risk_routing_label'], 0)

    def test_strict_boundary(self):
        base = {'classifier_confidence': .5, 'has_explicit_error': False, 'n_error_patterns': 0}
        at_boundary = evidence_routing({**base, 'confidence_margin': .5})
        above_boundary = evidence_routing({**base, 'confidence_margin': .4})
        self.assertAlmostEqual(at_boundary['risk_score'], .8)
        self.assertEqual(at_boundary['model_tier'], 'cheap')
        self.assertGreater(above_boundary['risk_score'], .8)
        self.assertEqual(above_boundary['model_tier'], 'strong')

    def test_rejects_invalid_evidence(self):
        base = {'classifier_confidence': .5, 'confidence_margin': .2,
                'has_explicit_error': True, 'n_error_patterns': 1}
        for invalid in ({'classifier_confidence': None}, {'confidence_margin': .8},
                        {'has_explicit_error': 1}, {'n_error_patterns': -1},
                        {'n_error_patterns': 0}):
            with self.subTest(invalid=invalid), self.assertRaises(ValueError):
                evidence_routing({**base, **invalid})

    def test_proxy_metrics_uses_strict_threshold(self):
        rows = [{'risk_routing_label': 0}, {'risk_routing_label': 1}]
        report = proxy_metrics(rows, [.8, .81])
        self.assertEqual(report['model_cheap'], 1)
        self.assertEqual(report['model_strong'], 1)
        self.assertEqual(report['agreement_accuracy'], 1)


if __name__ == '__main__':
    unittest.main()
