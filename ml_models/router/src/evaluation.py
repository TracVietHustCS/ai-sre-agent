"""Proxy-label metrics; undefined metrics are JSON null, not perfect scores."""
import numpy as np
from sklearn.metrics import accuracy_score, average_precision_score, balanced_accuracy_score, confusion_matrix, f1_score, roc_auc_score


def metrics(y, scores, threshold=.8):
    y = np.asarray(y, dtype=int)
    scores = np.asarray(scores, dtype=float)
    if not len(y) or len(y) != len(scores) or not np.isfinite(scores).all() or np.any((scores < 0) | (scores > 1)):
        raise ValueError('Invalid metric inputs')
    pred = (scores >= threshold).astype(int)
    tn, fp, fn, tp = confusion_matrix(y, pred, labels=[0, 1]).ravel().tolist()
    return {'samples': len(y), 'threshold': threshold, 'support_strong': tn + fp, 'support_cheap': tp + fn,
            'tn': tn, 'fp': fp, 'fn': fn, 'tp': tp,
            'precision_cheap': tp / (tp + fp) if tp + fp else None,
            'recall_cheap': tp / (tp + fn) if tp + fn else None,
            'false_cheap_rate': fp / (fp + tn) if fp + tn else None,
            'routing_rate': float(pred.mean()), 'accuracy': float(accuracy_score(y, pred)),
            'balanced_accuracy': float(balanced_accuracy_score(y, pred)) if len(set(y)) == 2 else None,
            'f1_cheap': float(f1_score(y, pred, zero_division=0)),
            'macro_f1': float(f1_score(y, pred, labels=[0, 1], average='macro', zero_division=0)),
            'average_precision': float(average_precision_score(y, scores)) if len(set(y)) == 2 else None,
            'roc_auc': float(roc_auc_score(y, scores)) if len(set(y)) == 2 else None}
