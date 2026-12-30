"""Standalone inference helper for the bundled Isolation Forest v2 detector.

Supports both real-time streaming (per-stream causal ring buffer of raw scores)
and offline batch scoring with causal group-isolated moving average smoothing.
"""
from collections import defaultdict, deque
from pathlib import Path

import joblib
import numpy as np

from .train_if_v2 import causal_moving_average


DEFAULT_ARTIFACT = Path(__file__).resolve().parent.parent / 'models' / '2026-12-30_rs_anomic_if_v2' / 'detector.joblib'


class AnomalyPredictor:
    """Stateful streaming and batch predictor for the anomaly detector bundle."""

    def __init__(self, artifact_path=DEFAULT_ARTIFACT):
        bundle = joblib.load(artifact_path)
        self.detector = bundle['detector']
        self.feature_names = tuple(bundle['feature_names'])
        scaler = bundle['scaler']
        if tuple(scaler['feature_names']) != self.feature_names:
            raise ValueError('Scaler feature order does not match bundle feature_names')
        self.mean = np.asarray(scaler['mean'], dtype=float)
        self.scale = np.asarray(scaler['scale'], dtype=float)
        self.smoothing_window = int(bundle.get('smoothing_window', 1))
        self.threshold = self.detector.threshold
        if self.threshold is None:
            raise ValueError('Bundled detector has no calibrated threshold')
        self._buffers = defaultdict(lambda: deque(maxlen=self.smoothing_window))

    def _extract_matrix(self, records):
        if not records:
            raise ValueError('records must be non-empty')
        rows = []
        for idx, rec in enumerate(records):
            row = []
            for name in self.feature_names:
                if name not in rec:
                    raise ValueError(f'Missing required feature {name!r} at index {idx}')
                val = rec[name]
                if isinstance(val, bool) or not isinstance(val, (int, float)):
                    raise ValueError(f'Non-numeric feature {name!r} at index {idx}')
                row.append(float(val))
            rows.append(row)
        x = np.asarray(rows, dtype=float)
        if not np.isfinite(x).all():
            raise ValueError('Non-finite metric value detected')
        return (x - self.mean) / self.scale

    def reset_stream(self, stream_id=None):
        """Clear causal smoothing buffer for one stream or all streams."""
        if stream_id is None:
            self._buffers.clear()
        else:
            self._buffers.pop(stream_id, None)

    def predict_one(self, metrics, stream_id='default'):
        """Score a single metric snapshot using the causal buffer for stream_id."""
        x_scaled = self._extract_matrix([metrics])
        raw_score = float(self.detector.score(x_scaled, self.feature_names)[0])
        buf = self._buffers[stream_id]
        buf.append(raw_score)
        smoothed_score = float(sum(buf) / len(buf))
        is_anomaly = smoothed_score > self.threshold
        return {
            'raw_score': raw_score,
            'smoothed_score': smoothed_score,
            'threshold': float(self.threshold),
            'is_anomaly': bool(is_anomaly),
            'label': 'ANOMALY' if is_anomaly else 'NORMAL',
            'window_filled': len(buf),
            'smoothing_window': self.smoothing_window,
        }

    def predict_batch(self, records, timestamps=None, group_ids=None):
        """Score a batch of metric dicts with causal within-group smoothing."""
        x_scaled = self._extract_matrix(records)
        raw_scores = self.detector.score(x_scaled, self.feature_names)
        if timestamps is None:
            timestamps = [int(r.get('timestamp', i)) for i, r in enumerate(records)]
        if group_ids is None:
            group_ids = ['default'] * len(records)
        smoothed = causal_moving_average(raw_scores, timestamps, group_ids, self.smoothing_window)
        results = []
        for rs, ss in zip(raw_scores, smoothed):
            is_anom = float(ss) > self.threshold
            results.append({
                'raw_score': float(rs),
                'smoothed_score': float(ss),
                'threshold': float(self.threshold),
                'is_anomaly': bool(is_anom),
                'label': 'ANOMALY' if is_anom else 'NORMAL',
            })
        return results
