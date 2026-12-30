"""Fixed D-004/D-006 experiment: normal-only fit, validation calibration."""
import csv
import hashlib
import json
import platform
from pathlib import Path

import joblib
import numpy as np
import sklearn
from sklearn.metrics import average_precision_score, roc_auc_score

from .detector import Detector, select_threshold


def sha(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def run():
    raw = Path('data/raw')
    split = Path('data/processed/2026-12-30_rs_anomic_split_v1')
    output = Path('results/2026-12-30_rs_anomic_if_v1')
    model_dir = Path('models/2026-12-30_rs_anomic_if_v1')
    if output.exists() or model_dir.exists():
        raise FileExistsError('Run directories already exist; preserve prior results')
    summary = json.loads((split / 'summary.json').read_text())
    for key, filename in [('json', 'rs_anomic_detector_55000.json'),
                          ('manifest', 'rs_anomic_detector_manifest.csv'),
                          ('report', 'rs_anomic_detector_report.json')]:
        if sha(raw / filename) != summary['input_sha256'][key]:
            raise ValueError('Source hash changed: ' + key)
    scaler = json.loads((split / 'scaler.json').read_text())
    names = tuple(summary['features'])
    if names != tuple(scaler['feature_names']):
        raise ValueError('Scaler feature order differs')
    with (split / 'split_manifest.csv').open(newline='', encoding='utf-8') as stream:
        manifest = list(csv.DictReader(stream))
    records = json.loads((raw / 'rs_anomic_detector_55000.json').read_text())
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
    x_train, x_val = (x_train - mean) / scale, (x_val - mean) / scale
    y_val = np.asarray([int(records[i]['label'] == 'ANOMALY') for i in validation])
    detector = Detector().fit_normal(x_train, names, verified_normal=True)
    scores = detector.score(x_val, names)
    calibration = select_threshold(scores, y_val)
    detector.threshold = calibration['threshold']
    metrics = {'train_normal_rows': len(train), 'validation_rows': len(validation),
               'validation_roc_auc': float(roc_auc_score(y_val, scores)),
               'validation_average_precision': float(average_precision_score(y_val, scores)),
               'calibration_status': calibration['status'], 'selected': calibration['selected'],
               'test_scored': False}
    eligible = [r for r in calibration['candidates'] if r['fpr'] <= .01]
    metrics['diagnostic_best_recall_at_fpr_01'] = max(eligible, key=lambda r: (r['recall'], r['threshold']))
    output.mkdir(parents=True)
    model_dir.mkdir(parents=True)
    artifact = {'detector': detector, 'scaler': scaler, 'feature_names': names}
    joblib.dump(artifact, model_dir / 'detector.joblib')
    restored = joblib.load(model_dir / 'detector.joblib')
    np.testing.assert_array_equal(restored['detector'].score(x_val, names), scores)
    config = {'model': vars(detector.config), 'features': names,
              'fit_subset': 'train NORMAL only', 'scaler': scaler,
              'split_manifest_sha256': sha(split / 'split_manifest.csv'),
              'input_sha256': summary['input_sha256'],
              'versions': {'python': platform.python_version(), 'numpy': np.__version__, 'sklearn': sklearn.__version__, 'joblib': joblib.__version__},
              'artifact_sha256': sha(model_dir / 'detector.joblib'), 'reload_scores_equal': True,
              'label_limitation': 'Scenario-level supplied labels, not verified per-timestamp faults'}
    for name, obj in [('metrics.json', metrics), ('calibration.json', calibration), ('config.json', config)]:
        (output / name).write_text(json.dumps(obj, indent=2) + '\n', encoding='utf-8')
    (model_dir / 'metadata.json').write_text(json.dumps(config, indent=2) + '\n', encoding='utf-8')
    with (output / 'validation_scores.csv').open('w', newline='', encoding='utf-8') as stream:
        writer = csv.writer(stream)
        writer.writerow(('sample_index', 'label', 'anomaly_score'))
        writer.writerows((i, int(y), float(score)) for i, y, score in zip(validation, y_val, scores))
    print(json.dumps(metrics, indent=2))


if __name__ == '__main__':
    run()
