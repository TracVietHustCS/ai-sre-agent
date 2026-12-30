import unittest

import numpy as np

from src.predict import AnomalyPredictor


NORMAL_SAMPLE = {
    'timestamp': 1700000000,
    'cpu_usage_cores': 0.0007,
    'memory_working_set_mb': 976.0,
    'memory_failure_rate': 0.0,
    'network_receive_bps': 330000.0,
    'network_transmit_bps': 490000.0,
    'network_receive_error_rate': 0.0,
    'network_transmit_error_rate': 0.0,
    'network_receive_drop_rate': 0.0,
    'req_rate': 1.5,
}

ANOMALY_SAMPLE = {
    'timestamp': 1700000005,
    'cpu_usage_cores': 0.25,
    'memory_working_set_mb': 920.0,
    'memory_failure_rate': 0.0,
    'network_receive_bps': 2200000.0,
    'network_transmit_bps': 3200000.0,
    'network_receive_error_rate': 0.0,
    'network_transmit_error_rate': 0.0,
    'network_receive_drop_rate': 0.0,
    'req_rate': 9.5,
}


class TestAnomalyPredictor(unittest.TestCase):
    def test_streaming_matches_batch_and_isolates_streams(self):
        predictor = AnomalyPredictor()
        seq = [dict(NORMAL_SAMPLE, timestamp=100 + 5 * i) for i in range(4)] + [
            dict(ANOMALY_SAMPLE, timestamp=120 + 5 * i) for i in range(12)
        ]
        batch = predictor.predict_batch(seq)
        stream = [predictor.predict_one(rec, stream_id='svc-a') for rec in seq]
        np.testing.assert_allclose(
            [r['raw_score'] for r in stream],
            [r['raw_score'] for r in batch],
        )
        np.testing.assert_allclose(
            [r['smoothed_score'] for r in stream],
            [r['smoothed_score'] for r in batch],
        )
        self.assertFalse(stream[0]['is_anomaly'])
        self.assertTrue(stream[-1]['is_anomaly'])

        # Separate stream_id must have an independent buffer
        other = predictor.predict_one(NORMAL_SAMPLE, stream_id='svc-b')
        self.assertEqual(other['window_filled'], 1)
        self.assertFalse(other['is_anomaly'])

    def test_missing_or_invalid_feature_raises(self):
        predictor = AnomalyPredictor()
        bad = dict(NORMAL_SAMPLE)
        del bad['req_rate']
        with self.assertRaises(ValueError):
            predictor.predict_one(bad)
        bad_bool = dict(NORMAL_SAMPLE, req_rate=True)
        with self.assertRaises(ValueError):
            predictor.predict_one(bad_bool)


if __name__ == '__main__':
    unittest.main()
