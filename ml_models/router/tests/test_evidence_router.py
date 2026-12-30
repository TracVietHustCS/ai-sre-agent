import unittest
from unittest.mock import patch

from src.evidence_router import evidence_routing, proxy_metrics


class EvidenceRouterTests(unittest.TestCase):
    def test_formula_and_direction(self):
        sample = {'classifier_confidence': .35, 'confidence_margin': .2,
                  'has_explicit_error': True, 'n_error_patterns': 1}
        result = evidence_routing(sample)
        self.assertAlmostEqual(result['evidence_score'], .5766822675)
        self.assertAlmostEqual(result['risk_score'], .4233177325)
        self.assertEqual(result['model_tier'], 'cheap')
        self.assertEqual(result['risk_routing_label'], 0)

    def test_strict_boundary(self):
        base = {'classifier_confidence': .5, 'confidence_margin': .2, 'has_explicit_error': False, 'n_error_patterns': 0}
        result = evidence_routing(base)
        self.assertEqual(result['model_tier'], 'strong')
        self.assertEqual(result['risk_score'], evidence_routing({**base, 'confidence_margin': 0})['risk_score'])
        with patch('src.evidence_router.RISK_THRESHOLD', result['risk_score']):
            self.assertEqual(evidence_routing(base)['model_tier'], 'cheap')
            self.assertEqual(evidence_routing({**base, 'classifier_confidence': .49})['model_tier'], 'strong')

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
