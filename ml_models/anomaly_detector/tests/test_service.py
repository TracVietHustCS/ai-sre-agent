"""Offline tests for the unified ML anomaly detector service."""
import unittest

from src.baseline import build_alert
from src.features import FEATURES
from src.predict import AnomalyPredictor
from src.service import adapt_predictor_scaler, evaluate_ml

NORMAL_SNAPSHOT = {
    **dict.fromkeys(FEATURES, 0.0),
    "cpu_usage_cores": 0.0007,
    "memory_working_set_mb": 976.0,
    "memory_failure_rate": 0.0,
    "network_receive_bps": 330000.0,
    "network_transmit_bps": 490000.0,
    "network_receive_error_rate": 0.0,
    "network_transmit_error_rate": 0.0,
    "network_receive_drop_rate": 0.0,
    "req_rate": 1.5,
    "latency_avg": 0.05,
}

ANOMALY_SNAPSHOT = {
    **dict.fromkeys(FEATURES, 0.0),
    "cpu_usage_cores": 0.25,
    "memory_working_set_mb": 920.0,
    "memory_failure_rate": 0.0,
    "network_receive_bps": 2200000.0,
    "network_transmit_bps": 3200000.0,
    "network_receive_error_rate": 0.0,
    "network_transmit_error_rate": 0.0,
    "network_receive_drop_rate": 0.0,
    "req_rate": 9.5,
    "latency_avg": 1.8,
}


class TestAnomalyService(unittest.TestCase):
    def test_ml_normal_and_anomaly_detection_and_alert_contract(self):
        predictor = AnomalyPredictor()
        hit, feature, detail = evaluate_ml(predictor, NORMAL_SNAPSHOT, stream_id="demo/shop-api")
        self.assertFalse(hit)
        self.assertEqual(feature, "")
        self.assertEqual(detail["rule"], "isolation-forest-v2")
        self.assertEqual(detail["window_filled"], 1)

        # Feed anomaly snapshots so smoothed score exceeds calibrated threshold
        for _ in range(12):
            hit, feature, detail = evaluate_ml(predictor, ANOMALY_SNAPSHOT, stream_id="demo/shop-api")
        self.assertTrue(hit)
        self.assertIn(feature, predictor.feature_names)
        self.assertGreater(detail["smoothed_score"], detail["threshold"])

        alert = build_alert(
            feature,
            detail,
            1_700_000_000,
            ANOMALY_SNAPSHOT,
            source="anomaly-detector-if-v2",
        )
        self.assertEqual(alert["source"], "anomaly-detector-if-v2")
        self.assertEqual(alert["deployment"], "shop-api")
        self.assertEqual(alert["metric"], feature)
        self.assertEqual(set(alert["snapshot"]), set(FEATURES))

    def test_missing_required_feature_skips_by_default_and_fills_when_enabled(self):
        predictor = AnomalyPredictor()
        incomplete = dict(NORMAL_SNAPSHOT, req_rate=None)

        hit, feature, detail = evaluate_ml(predictor, incomplete, stream_id="demo/incomplete")
        self.assertFalse(hit)
        self.assertEqual(feature, "")
        self.assertEqual(detail["status"], "insufficient_data")
        self.assertEqual(detail["missing_features"], ["req_rate"])

        hit_fill, _, detail_fill = evaluate_ml(
            predictor,
            incomplete,
            stream_id="demo/incomplete-fill",
            fill_missing_zero=True,
        )
        self.assertFalse(hit_fill)
        self.assertEqual(detail_fill["filled_zero_features"], ["req_rate"])
        self.assertEqual(detail_fill["window_filled"], 1)

    def test_threshold_override_controls_decision(self):
        predictor = AnomalyPredictor()
        hit_low, feature, detail = evaluate_ml(
            predictor,
            NORMAL_SNAPSHOT,
            stream_id="demo/override",
            threshold_override=0.0,
        )
        self.assertTrue(hit_low)
        self.assertIn(feature, predictor.feature_names)
        self.assertEqual(detail["threshold"], 0.0)

    def test_adapt_normal_handles_shop_api_scale_domain_shift(self):
        """Shop-api runs at ~40MB RAM (vs ~982MB RobotShop train): adapt-normal keeps
        normal traffic quiet and still catches memory-leak (80MB) & traffic-spike (10x)."""
        predictor = AnomalyPredictor()
        shop_normal = {
            **dict.fromkeys(FEATURES, 0.0),
            "cpu_usage_cores": 0.02,
            "memory_working_set_mb": 40.0,
            "memory_failure_rate": 0.0,
            "network_receive_bps": 4000.0,
            "network_transmit_bps": 6000.0,
            "network_receive_error_rate": 0.0,
            "network_transmit_error_rate": 0.0,
            "network_receive_drop_rate": 0.0,
            "req_rate": 3.0,
            "latency_avg": 0.05,
        }
        history = [
            {
                **shop_normal,
                "memory_working_set_mb": 40.0 + (i % 3) * 0.5,
                "req_rate": 3.0 + (i % 3) * 0.1,
            }
            for i in range(20)
        ]
        info = adapt_predictor_scaler(predictor, history, min_points=10)
        self.assertEqual(len(info["adapted"]), len(predictor.feature_names))
        self.assertEqual(info["skipped"], [])

        # Normal shop-api (~40MB) must stay quiet
        for _ in range(12):
            hit_norm, _, detail_norm = evaluate_ml(predictor, shop_normal, stream_id="shop/normal")
        self.assertFalse(hit_norm)
        self.assertLess(detail_norm["smoothed_score"], detail_norm["threshold"])

        # Memory leak (40MB -> 80MB) must be caught
        shop_leak = {**shop_normal, "memory_working_set_mb": 80.0}
        for _ in range(12):
            hit_leak, feat_leak, detail_leak = evaluate_ml(predictor, shop_leak, stream_id="shop/leak")
        self.assertTrue(hit_leak)
        self.assertEqual(feat_leak, "memory_working_set_mb")
        self.assertGreater(detail_leak["smoothed_score"], detail_leak["threshold"])

        # Traffic spike (3 req/s -> 30 req/s, network x10) must be caught
        shop_spike = {
            **shop_normal,
            "cpu_usage_cores": 0.20,
            "network_receive_bps": 40000.0,
            "network_transmit_bps": 60000.0,
            "req_rate": 30.0,
        }
        for _ in range(12):
            hit_spike, feat_spike, detail_spike = evaluate_ml(predictor, shop_spike, stream_id="shop/spike")
        self.assertTrue(hit_spike)
        self.assertGreater(detail_spike["smoothed_score"], detail_spike["threshold"])


if __name__ == "__main__":
    unittest.main()
