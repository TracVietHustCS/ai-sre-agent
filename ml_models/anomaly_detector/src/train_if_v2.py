"""Controlled Isolation Forest v2 training with causal score smoothing (D-008).

Fits strictly on D-006 NORMAL training rows (35,060 rows, 9 approved features),
applies causal group-isolated moving average smoothing to anomaly scores,
calibrates threshold strictly on validation, and never scores held-out test.
"""
import csv
import hashlib
import json
import platform
from collections import defaultdict
from pathlib import Path

import joblib
import numpy as np
import sklearn
from sklearn.metrics import average_precision_score, roc_auc_score

from .detector import Config, Detector, select_threshold


SMOOTHING_WINDOW = 12
IF_CONFIG = Config(
    n_estimators=200,
    max_samples=2048,
    contamination='auto',
    random_state=42,
    n_jobs=-1,
)


def sha(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def causal_moving_average(scores, timestamps, group_ids, window):
    """Causal moving average strictly within each group ordered by timestamp.

    Uses only past and current observations [t - window + 1 .. t] inside each
    group_id. Never leaks across groups or from future timestamps.
    """
    if isinstance(window, bool) or not isinstance(window, int) or window < 1:
        raise ValueError('window must be an integer >= 1')
    scores = np.asarray(scores, dtype=float)
    if scores.ndim != 1:
        raise ValueError('scores must be 1D')
    if len(scores) != len(timestamps) or len(scores) != len(group_ids):
        raise ValueError('scores, timestamps, and group_ids must have equal length')
    if window == 1 or len(scores) == 0:
        return scores.copy()

    out = np.empty_like(scores, dtype=float)
    groups = defaultdict(list)
    for pos, gid in enumerate(group_ids):
        groups[gid].append(pos)
    for positions in groups.values():
        positions.sort(key=lambda p: (int(timestamps[p]), p))
        vals = scores[positions]
        csum = np.cumsum(vals)
        for t, pos in enumerate(positions):
            lo = max(0, t - window + 1)
            cnt = t - lo + 1
            total = csum[t] - (csum[lo - 1] if lo > 0 else 0.0)
            out[pos] = total / cnt
    return out


def _per_family_recall(scores, threshold, val_indices, manifest):
    by_family = defaultdict(list)
    for pos, idx in enumerate(val_indices):
        if manifest[idx]['label'] == 'ANOMALY':
            by_family[manifest[idx]['scenario_family']].append(pos)
    result = {}
    for fam, positions in sorted(by_family.items()):
        hits = int(np.sum(scores[positions] > threshold))
        total = len(positions)
        result[fam] = {'tp': hits, 'total': total, 'recall': hits / total}
    return result


def run():
    raw = Path('data/raw')
    split = Path('data/processed/2026-12-30_rs_anomic_split_v1')
    output = Path('results/2026-12-30_rs_anomic_if_v2')
    model_dir = Path('models/2026-12-30_rs_anomic_if_v2')
    if output.exists() or model_dir.exists():
        raise FileExistsError('Run directories already exist; preserve prior results')

    summary = json.loads((split / 'summary.json').read_text(encoding='utf-8'))
    for key, filename in [('json', 'rs_anomic_detector_55000.json'),
                          ('manifest', 'rs_anomic_detector_manifest.csv'),
                          ('report', 'rs_anomic_detector_report.json')]:
        if sha(raw / filename) != summary['input_sha256'][key]:
            raise ValueError('Source hash changed: ' + key)

    scaler = json.loads((split / 'scaler.json').read_text(encoding='utf-8'))
    names = tuple(summary['features'])
    if names != tuple(scaler['feature_names']):
        raise ValueError('Scaler feature order differs')

    with (split / 'split_manifest.csv').open(newline='', encoding='utf-8') as stream:
        manifest = list(csv.DictReader(stream))
    records = json.loads((raw / 'rs_anomic_detector_55000.json').read_text(encoding='utf-8'))
    if len(manifest) != len(records):
        raise ValueError('Row count mismatch')

    train, validation = [], []
    for i, row in enumerate(manifest):
        if int(row['sample_index']) != i:
            raise ValueError('Invalid manifest index')
        if row['split'] == 'train' and row['label'] == 'NORMAL':
            train.append(i)
        elif row['split'] == 'validation':
            validation.append(i)

    for i in train + validation:
        if records[i]['label'] != manifest[i]['label'] or records[i]['timestamp'] != int(manifest[i]['timestamp']):
            raise ValueError('Development row metadata mismatch')

    x_train = np.asarray([[records[i][n] for n in names] for i in train], dtype=float)
    x_val = np.asarray([[records[i][n] for n in names] for i in validation], dtype=float)
    mean, scale = np.asarray(scaler['mean']), np.asarray(scaler['scale'])
    if len(train) != scaler['n_samples_seen'] or not np.allclose(x_train.mean(axis=0), mean, rtol=1e-10, atol=1e-12):
        raise ValueError('Scaler does not match normal train')
    expected_scale = x_train.std(axis=0)
    expected_scale[expected_scale == 0] = 1
    if not np.allclose(scale, expected_scale, rtol=1e-10, atol=1e-12):
        raise ValueError('Scaler variance does not match normal train')

    x_train_s = (x_train - mean) / scale
    x_val_s = (x_val - mean) / scale
    y_val = np.asarray([int(records[i]['label'] == 'ANOMALY') for i in validation])
    val_ts = [int(manifest[i]['timestamp']) for i in validation]
    val_groups = [manifest[i]['split_group'] for i in validation]

    detector = Detector(IF_CONFIG).fit_normal(x_train_s, names, verified_normal=True)
    raw_scores = detector.score(x_val_s, names)
    smooth_scores = causal_moving_average(raw_scores, val_ts, val_groups, SMOOTHING_WINDOW)

    calibration = select_threshold(smooth_scores, y_val)
    detector.threshold = calibration['threshold']

    window_diagnostics = {}
    for w in (1, 6, 9, 12):
        w_scores = causal_moving_average(raw_scores, val_ts, val_groups, w)
        w_cal = select_threshold(w_scores, y_val)
        elig = [r for r in w_cal['candidates'] if r['fpr'] <= 0.01]
        best = max(elig, key=lambda r: (r['recall'], r['threshold']))
        thr = w_cal['threshold'] if w_cal['threshold'] is not None else best['threshold']
        window_diagnostics[f'w{w}'] = {
            'roc_auc': float(roc_auc_score(y_val, w_scores)),
            'average_precision': float(average_precision_score(y_val, w_scores)),
            'calibration_status': w_cal['status'],
            'threshold': thr,
            'best_under_fpr_01': best,
            'per_family_recall': _per_family_recall(w_scores, thr, validation, manifest),
        }

    # Separate read-only diagnostic on real high-load-1500 addition (not used for fit/calibration)
    real573_path = raw / 'detector_anomaly_real_573.json'
    real573_diag = None
    if real573_path.exists() and detector.threshold is not None:
        r573 = json.loads(real573_path.read_text(encoding='utf-8'))
        x_r573_s = (np.asarray([[row[n] for n in names] for row in r573], dtype=float) - mean) / scale
        r573_raw = detector.score(x_r573_s, names)
        r573_ts = [int(row['timestamp']) for row in r573]
        r573_groups = ['high-load-1500'] * len(r573)
        r573_smooth = causal_moving_average(r573_raw, r573_ts, r573_groups, SMOOTHING_WINDOW)
        hits = int(np.sum(r573_smooth > detector.threshold))
        real573_diag = {
            'source_file': str(real573_path),
            'sha256': sha(real573_path),
            'rows': len(r573),
            'detected': hits,
            'recall': hits / len(r573),
            'note': 'Separate read-only diagnostic on single high-load-1500 run; not used for training or threshold selection',
        }

    metrics = {
        'train_normal_rows': len(train),
        'validation_rows': len(validation),
        'smoothing_window': SMOOTHING_WINDOW,
        'validation_roc_auc': float(roc_auc_score(y_val, smooth_scores)),
        'validation_average_precision': float(average_precision_score(y_val, smooth_scores)),
        'calibration_status': calibration['status'],
        'selected': calibration['selected'],
        'per_family_recall': _per_family_recall(smooth_scores, detector.threshold, validation, manifest)
        if detector.threshold is not None else None,
        'window_diagnostics': window_diagnostics,
        'real573_diagnostic': real573_diag,
        'test_scored': False,
    }

    output.mkdir(parents=True)
    model_dir.mkdir(parents=True)
    artifact = {
        'detector': detector,
        'scaler': scaler,
        'feature_names': names,
        'smoothing_window': SMOOTHING_WINDOW,
        'smoothing_method': 'causal_moving_average',
    }
    joblib.dump(artifact, model_dir / 'detector.joblib')
    restored = joblib.load(model_dir / 'detector.joblib')
    restored_raw = restored['detector'].score(x_val_s, names)
    restored_smooth = causal_moving_average(restored_raw, val_ts, val_groups, restored['smoothing_window'])
    np.testing.assert_array_equal(restored_raw, raw_scores)
    np.testing.assert_array_equal(restored_smooth, smooth_scores)
    assert restored['detector'].threshold == detector.threshold

    config = {
        'model': vars(detector.config),
        'features': names,
        'fit_subset': 'train NORMAL only',
        'scaler': scaler,
        'smoothing_window': SMOOTHING_WINDOW,
        'smoothing_method': 'causal_moving_average_within_group',
        'threshold': detector.threshold,
        'split_manifest_sha256': sha(split / 'split_manifest.csv'),
        'input_sha256': summary['input_sha256'],
        'versions': {
            'python': platform.python_version(),
            'numpy': np.__version__,
            'sklearn': sklearn.__version__,
            'joblib': joblib.__version__,
        },
        'artifact_sha256': sha(model_dir / 'detector.joblib'),
        'reload_scores_equal': True,
        'label_limitation': 'Scenario-level supplied labels, not verified per-timestamp faults',
    }
    for name, obj in [('metrics.json', metrics), ('calibration.json', calibration), ('config.json', config)]:
        (output / name).write_text(json.dumps(obj, indent=2) + '\n', encoding='utf-8')
    (model_dir / 'metadata.json').write_text(json.dumps(config, indent=2) + '\n', encoding='utf-8')
    with (output / 'validation_scores.csv').open('w', newline='', encoding='utf-8') as stream:
        writer = csv.writer(stream)
        writer.writerow(('sample_index', 'label', 'raw_anomaly_score', 'smoothed_anomaly_score', 'predicted_anomaly'))
        thr = detector.threshold
        writer.writerows(
            (i, int(y), float(rs), float(ss), int(ss > thr) if thr is not None else -1)
            for i, y, rs, ss in zip(validation, y_val, raw_scores, smooth_scores)
        )

    sel = calibration['selected']
    summary_lines = [
        '# Isolation Forest v2 (Tuned + Causal Score Smoothing)',
        '',
        '- Fit subset: 35,060 `NORMAL` training rows (D-006 frozen split & StandardScaler), 9 approved features.',
        f'- Model config: `n_estimators={IF_CONFIG.n_estimators}`, `max_samples={IF_CONFIG.max_samples}`, `contamination={IF_CONFIG.contamination}`, `random_state={IF_CONFIG.random_state}`.',
        f'- Score smoothing: causal moving average (`window={SMOOTHING_WINDOW}`, strictly within `split_group`, ordered by `timestamp`).',
        f'- Validation (8,157 rows; 7,257 NORMAL / 900 ANOMALY): ROC-AUC `{metrics["validation_roc_auc"]:.6f}`, AP `{metrics["validation_average_precision"]:.6f}`.',
        f'- Calibration status: `{calibration["status"]}`, threshold `{detector.threshold:.6f}`, FPR `{sel["fpr"]:.6f}`, Recall `{sel["recall"]:.6f}`, F1 `{sel["f1"]:.6f}`.',
        f'- Per-family validation recall: `packet_loss` {metrics["per_family_recall"]["packet_loss"]["tp"]}/{metrics["per_family_recall"]["packet_loss"]["total"]} ({metrics["per_family_recall"]["packet_loss"]["recall"]:.4f}), `response_delay` {metrics["per_family_recall"]["response_delay"]["tp"]}/{metrics["per_family_recall"]["response_delay"]["total"]} ({metrics["per_family_recall"]["response_delay"]["recall"]:.4f}).',
        f'- Separate read-only diagnostic (`detector_anomaly_real_573.json`, `high-load-1500`): {real573_diag["detected"]}/{real573_diag["rows"]} ({real573_diag["recall"]:.4f}).',
        '- Held-out test set (8,235 rows): NOT scored (`test_scored: false`).',
    ]
    (output / 'summary.md').write_text('\n'.join(summary_lines) + '\n', encoding='utf-8')
    print(json.dumps(metrics, indent=2))


if __name__ == '__main__':
    run()
