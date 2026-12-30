import unittest

import numpy as np

from src.train_if_v2 import causal_moving_average


class TestCausalMovingAverage(unittest.TestCase):
    def test_strictly_causal_future_values_do_not_affect_past(self):
        scores_a = np.array([1.0, 2.0, 3.0, 4.0, 100.0])
        scores_b = np.array([1.0, 2.0, 3.0, 4.0, 9999.0])
        ts = [10, 20, 30, 40, 50]
        groups = ['g1'] * 5
        out_a = causal_moving_average(scores_a, ts, groups, window=3)
        out_b = causal_moving_average(scores_b, ts, groups, window=3)
        np.testing.assert_allclose(out_a[:4], out_b[:4])
        np.testing.assert_allclose(out_a[:4], [1.0, 1.5, 2.0, 3.0])

    def test_group_isolation_prevents_cross_group_leakage(self):
        scores = np.array([10.0, 10.0, 1.0, 1.0])
        ts = [1, 2, 3, 4]
        groups = ['g1', 'g1', 'g2', 'g2']
        out = causal_moving_average(scores, ts, groups, window=3)
        np.testing.assert_allclose(out, [10.0, 10.0, 1.0, 1.0])

    def test_unsorted_timestamps_are_ordered_within_group_and_mapped_back(self):
        scores = np.array([4.0, 2.0, 6.0])
        ts = [20, 10, 30]
        groups = ['g1', 'g1', 'g1']
        out = causal_moving_average(scores, ts, groups, window=2)
        # Ordered by ts: 10->2.0 (avg 2.0), 20->4.0 (avg 3.0), 30->6.0 (avg 5.0)
        np.testing.assert_allclose(out, [3.0, 2.0, 5.0])

    def test_window_one_is_identity_and_invalid_window_raises(self):
        scores = np.array([0.2, 0.8])
        out = causal_moving_average(scores, [1, 2], ['g', 'g'], window=1)
        np.testing.assert_array_equal(out, scores)
        with self.assertRaises(ValueError):
            causal_moving_average(scores, [1, 2], ['g', 'g'], window=0)
        with self.assertRaises(ValueError):
            causal_moving_average(scores, [1, 2], ['g', 'g'], window=True)


if __name__ == '__main__':
    unittest.main()
