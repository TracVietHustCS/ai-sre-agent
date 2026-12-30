"""D-004 foundation. No data discovery, automatic split or fitting on import."""
from dataclasses import dataclass
import numpy as np
from sklearn.ensemble import IsolationForest


FORBIDDEN = {'timestamp', 'namespace', 'pod_name', 'pod_uid', 'workload',
             'node_name', 'run_id', 'source', 'incident_id', 'is_anomaly',
             'anomaly_type', 'fault_start', 'fault_end', 'label'}


@dataclass(frozen=True)
class Config:
    n_estimators: int = 100
    max_samples: object = 'auto'
    contamination: object = 'auto'
    random_state: int = 42
    n_jobs: int = -1


def matrix(values, names):
    names = tuple(names)
    if not names or any(not isinstance(n, str) or not n.strip() for n in names):
        raise ValueError('Explicit nonempty feature names required')
    if len(set(names)) != len(names) or FORBIDDEN.intersection(names):
        raise ValueError('Duplicate or forbidden metadata/label features')
    x = np.asarray(values, dtype=float)
    if x.ndim != 2 or not len(x) or x.shape[1] != len(names):
        raise ValueError('Expected nonempty rows matching feature order')
    if not np.isfinite(x).all():
        raise ValueError('insufficient_data: missing or nonfinite feature values')
    return x, names


class Detector:
    def __init__(self, config=None):
        self.config = config or Config()
        self.model = None
        self.feature_names = None
        self.threshold = None

    def fit_normal(self, values, feature_names, *, verified_normal=False):
        """Caller supplies audited normal TRAIN only; never auto-select rows."""
        if verified_normal is not True:
            raise ValueError('Explicit confirmation of audited normal training input required')
        x, names = matrix(values, feature_names)
        model = IsolationForest(**vars(self.config)).fit(x)
        self.model, self.feature_names, self.threshold = model, names, None
        return self

    def score(self, values, feature_names):
        if self.model is None:
            raise ValueError('Model has not been fitted')
        x, names = matrix(values, feature_names)
        if names != self.feature_names:
            raise ValueError('Feature names/order differ from training')
        return -self.model.score_samples(x)

    def calibrate(self, values, labels, feature_names):
        """Use approved validation only; does not fit estimator or read files."""
        self.threshold = None
        report = select_threshold(self.score(values, feature_names), labels)
        if report['status'] == 'selected':
            self.threshold = report['threshold']
        return report

    def predict(self, values, feature_names):
        if self.threshold is None:
            raise ValueError('No qualifying validation threshold available')
        scores = self.score(values, feature_names)
        return {'anomaly_score': scores, 'is_anomaly': scores > self.threshold,
                'threshold': self.threshold}


def select_threshold(scores, labels, *, fpr_target=.01, recall_target=.90):
    """Exact sorted validation search, strict score > threshold; unknowns rejected.

    Unique observed scores exhaust distinct classifications. No test data access.
    Report every candidate, including the maximum score (zero detections).
    """
    s, y = np.asarray(scores, dtype=float), np.asarray(labels)
    if s.ndim != 1 or y.shape != s.shape or not len(s) or not np.isfinite(s).all():
        raise ValueError('Aligned finite nonempty validation scores/labels required')
    if set(y.tolist()) != {0, 1}:
        raise ValueError('Validation requires both verified normal and anomaly labels; exclude unknowns')
    if not (0 <= fpr_target <= 1 and 0 < recall_target <= 1):
        raise ValueError('Invalid validation targets')
    order = np.argsort(s, kind='stable')
    sorted_s, sorted_y = s[order], y[order]
    thresholds, counts = np.unique(sorted_s, return_counts=True)
    ends = np.cumsum(counts) - 1
    positives = int(y.sum())
    negatives = len(y) - positives
    cumulative_tp = np.cumsum(sorted_y)
    records = []
    for t, end in zip(thresholds, ends):
        fn = int(cumulative_tp[end])
        tn = int(end + 1 - fn)
        tp, fp = positives - fn, negatives - tn
        records.append(dict(threshold=float(t), tp=tp, fp=fp, tn=tn, fn=fn,
                            fpr=fp / negatives, recall=tp / positives,
                            f1=2 * tp / (2 * tp + fp + fn) if tp else 0.))
    eligible = [r for r in records if r['fpr'] <= fpr_target and r['recall'] >= recall_target]
    best = max(eligible, key=lambda r: (r['recall'], r['f1'], r['threshold'])) if eligible else None
    return dict(status='selected' if best else 'targets_not_met',
                threshold=best['threshold'] if best else None, selected=best,
                normal_count=negatives, anomaly_count=positives,
                fpr_target=fpr_target, recall_target=recall_target, candidates=records)
