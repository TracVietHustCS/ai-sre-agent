"""Offline evidence-rule dataset and a model that imitates the earlier D-010 weak labels.

The rule is the authoritative policy. The fitted model is an optional proxy,
not an estimate of observed Cheap-model success.
"""
import argparse
from collections import Counter
import json
import math
from pathlib import Path
import platform

import joblib
import numpy as np
import sklearn
from sklearn.metrics import accuracy_score, confusion_matrix, f1_score
from threadpoolctl import threadpool_limits

from src.features import FEATURE_VERSION, NORMALIZATION_VERSION, classifier_features, extract_text_features
from src.modeling import classifier_pipeline, feature_matrix, router_pipeline
from src.splitting import cv_folds
from src.train import digest, fit_checked, oof_classifier, write_json


RUN_METHOD = 'evidence_risk_heuristic_v1'
# RUN_METHOD identifies the existing artifact manifest.
POLICY_VERSION = 'D-011'
RISK_THRESHOLD = 0.55062538
PROXY_THRESHOLD = 0.8
WEIGHTS = {'classifier_confidence': 0.65125805, 'confidence_margin': 0.0,
           'explicit_error': 0.34874195, 'one_known_pattern': 0.0}


def evidence_routing(features):
    """Return a deterministic rule result. Class 1 denotes Strong."""
    confidence = features.get('classifier_confidence')
    margin = features.get('confidence_margin')
    patterns = features.get('n_error_patterns')
    explicit = features.get('has_explicit_error')
    if (isinstance(confidence, bool) or not isinstance(confidence, (int, float))
            or not math.isfinite(confidence) or not 0 <= confidence <= 1
            or isinstance(margin, bool) or not isinstance(margin, (int, float))
            or not math.isfinite(margin) or not 0 <= margin <= confidence
            or isinstance(patterns, bool) or not isinstance(patterns, int) or patterns < 0
            or type(explicit) is not bool or (explicit and patterns == 0)):
        raise ValueError('Invalid required evidence features')
    e = int(explicit)
    k = int(patterns == 1)
    evidence = (WEIGHTS['classifier_confidence'] * confidence
                + WEIGHTS['confidence_margin'] * margin
                + WEIGHTS['explicit_error'] * e
                + WEIGHTS['one_known_pattern'] * k)
    risk = 1.0 - evidence
    strong = int(risk > RISK_THRESHOLD)
    return {'policy_version': POLICY_VERSION, 'evidence_score': evidence, 'risk_score': risk, 'risk_routing_label': strong,
            'model_tier': 'strong' if strong else 'cheap', 'evidence_explicit_error': e,
            'known_error_pattern_score': k}


def extend(rows):
    return [{**row, **evidence_routing(row), 'risk_label_method': RUN_METHOD,
             'risk_label_verified': False} for row in rows]


def strong_probability(model, rows, columns):
    if list(model.classes_) != [0, 1]:
        raise ValueError('Expected proxy model classes [0, 1]')
    return model.predict_proba(feature_matrix(rows, columns))[:, 1]


def proxy_metrics(rows, probabilities):
    y = np.array([r['risk_routing_label'] for r in rows], dtype=int)
    p = np.asarray(probabilities, dtype=float)
    if len(y) != len(p) or not np.isfinite(p).all() or np.any((p < 0) | (p > 1)):
        raise ValueError('Invalid proxy predictions')
    pred = (p > PROXY_THRESHOLD).astype(int)
    cheap_correct, false_strong, false_cheap, strong_correct = confusion_matrix(y, pred, labels=[0, 1]).ravel()
    return {'samples': len(y), 'rule_cheap': int(sum(y == 0)), 'rule_strong': int(sum(y == 1)),
            'model_cheap': int(sum(pred == 0)), 'model_strong': int(sum(pred == 1)),
            'cheap_correct': int(cheap_correct), 'false_strong': int(false_strong),
            'false_cheap': int(false_cheap), 'strong_correct': int(strong_correct),
            'agreement_accuracy': float(accuracy_score(y, pred)),
            'macro_f1': float(f1_score(y, pred, labels=[0, 1], average='macro', zero_division=0)),
            'strong_precision': (float(strong_correct / (strong_correct + false_strong))
                                 if strong_correct + false_strong else None),
            'strong_recall': (float(strong_correct / (strong_correct + false_cheap))
                              if strong_correct + false_cheap else None)}


def _source_rows(rows):
    keys = ('text', 'label', 'incident_id', 'scenario_family', 'variant_id', 'workload', 'source_id')
    return [{key: row[key] for key in keys} for row in rows]


def _fold_features(fit_rows, predict_rows, fit_groups):
    fit_source = _source_rows(fit_rows)
    predict_source = _source_rows(predict_rows)
    fit_text = [extract_text_features(r['text'])[0] for r in fit_source]
    predict_text = [extract_text_features(r['text'])[0] for r in predict_source]
    fit_features, inner = oof_classifier(fit_source, fit_groups, fit_text)
    clf = classifier_pipeline()
    fit_checked(clf, [r['text'] for r in fit_source], [r['label'] for r in fit_source])
    probabilities = clf.predict_proba([r['text'] for r in predict_source])
    predict_features = [{**raw, **text_features,
                         **classifier_features(list(clf.classes_), p)}
                        for raw, text_features, p in zip(predict_source, predict_text, probabilities, strict=True)]
    return extend(fit_features), extend(predict_features), inner


def run(dataset, split_manifest, classifier_artifact, run_id):
    if not run_id or any(c not in 'abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789-_' for c in run_id):
        raise ValueError('Invalid run ID')
    output = Path('results') / run_id
    data = Path('data/processed') / run_id
    models = Path('models') / run_id
    if any(p.exists() for p in (output, data, models)):
        raise FileExistsError('Preserve existing run directories')
    raw_hash = digest(dataset)
    split_hash = digest(split_manifest)
    rows = json.loads(Path(dataset).read_text(encoding='utf-8'))
    manifest = json.loads(Path(split_manifest).read_text(encoding='utf-8'))
    by_id = {r['source_id']: r for r in manifest}
    if len(by_id) != len(manifest) or len({r['source_id'] for r in rows}) != len(rows):
        raise ValueError('Duplicate source ID')
    if any(r['source_id'] not in by_id or r['split'] != by_id[r['source_id']]['split']
           or r['split'] not in ('train', 'validation') for r in rows):
        raise ValueError('Dataset does not match frozen development split')
    train = extend([r for r in rows if r['split'] == 'train'])
    valid = extend([r for r in rows if r['split'] == 'validation'])
    if set(r['risk_routing_label'] for r in train) != {0, 1}:
        raise ValueError('Training target has only one class')
    train_groups = [by_id[r['source_id']]['group'] for r in train]
    valid_groups = {by_id[r['source_id']]['group'] for r in valid}
    if set(train_groups) & valid_groups:
        raise ValueError('Frozen group overlap')
    for directory in (output, data, models):
        directory.mkdir(parents=True)
    write_json(data / 'train.json', train)
    write_json(data / 'validation.json', valid)
    write_json(data / 'router_dataset.json', train + valid)
    config = {'method': RUN_METHOD, 'threshold': RISK_THRESHOLD, 'boundary': 'risk_score > 0.55062538 -> strong; otherwise cheap',
              'weights': WEIGHTS, 'E': 'int(has_explicit_error)', 'K': 'int(n_error_patterns == 1)',
              'target': 'risk_routing_label (1=strong, 0=cheap)', 'label_verified': False,
              'dataset_sha256': raw_hash, 'split_sha256': split_hash, 'source_classifier_sha256': digest(classifier_artifact),
              'split': 'frozen D-006 train/validation; test locked', 'cv': '5-fold nested SGKF with fold-local classifier OOF',
              'model': 'existing Logistic Regression router_pipeline, no tuning',
              'versions': {'python': platform.python_version(), 'sklearn': sklearn.__version__, 'joblib': joblib.__version__}}
    write_json(output / 'config.json', config)
    clf = joblib.load(classifier_artifact)
    observed = clf.predict_proba([r['text'] for r in valid]).max(axis=1)
    np.testing.assert_allclose(observed, [r['classifier_confidence'] for r in valid], atol=1e-12, rtol=0)
    with threadpool_limits(limits=1):
        model, columns = router_pipeline(train)
        train_warnings = fit_checked(model, feature_matrix(train, columns), [r['risk_routing_label'] for r in train])
        valid_prob = strong_probability(model, valid, columns)
        joblib.dump(model, models / 'router.pkl')
        joblib.dump(clf, models / 'classifier_train_only.joblib')
        np.testing.assert_allclose(valid_prob, strong_probability(joblib.load(models / 'router.pkl'), valid, columns), atol=1e-12, rtol=0)
        fold_reports = []
        cv_predictions = []
        folds = cv_folds([r['risk_routing_label'] for r in train], train_groups, folds=5, seed=42)
        for fold, (fit_idx, predict_idx) in enumerate(folds, 1):
            fit_rows = [train[i] for i in fit_idx]
            predict_rows = [train[i] for i in predict_idx]
            fit_features, predict_features, inner = _fold_features(fit_rows, predict_rows, [train_groups[i] for i in fit_idx])
            if set(r['risk_routing_label'] for r in fit_features) != {0, 1}:
                raise ValueError(f'Outer fold {fold} has only one target class')
            fold_model, fold_columns = router_pipeline(fit_features)
            fold_warnings = fit_checked(fold_model, feature_matrix(fit_features, fold_columns),
                                        [r['risk_routing_label'] for r in fit_features])
            p = strong_probability(fold_model, predict_features, fold_columns)
            fold_reports.append({'fold': fold, 'metrics': proxy_metrics(predict_features, p),
                                 'warnings': fold_warnings, 'inner_classifier_folds': len(inner),
                                 'fit_groups': len({train_groups[i] for i in fit_idx}),
                                 'predict_groups': len({train_groups[i] for i in predict_idx})})
            cv_predictions += [{'source_id': r['source_id'], 'fold': fold,
                                'rule_risk_score': r['risk_score'], 'rule_strong': r['risk_routing_label'],
                                'model_strong_probability': float(prob)} for r, prob in zip(predict_features, p, strict=True)]
            write_json(output / 'cv_progress.json', fold_reports)
            print(f'Nested evidence Router CV {fold}/5 complete', flush=True)
    if len(cv_predictions) != len(train) or len({r['source_id'] for r in cv_predictions}) != len(train):
        raise ValueError('Incomplete CV coverage')
    write_json(output / 'cv_predictions.json', cv_predictions)
    write_json(output / 'validation_predictions.json', [
        {'source_id': r['source_id'], 'rule_risk_score': r['risk_score'], 'rule_strong': r['risk_routing_label'],
         'model_strong_probability': float(p)} for r, p in zip(valid, valid_prob, strict=True)])
    cv_truth = [{'risk_routing_label': r['rule_strong']} for r in cv_predictions]
    results = {'rule_counts': {s: dict(Counter(r['model_tier'] for r in part)) for s, part in [('train', train), ('validation', valid)]},
               'validation_model_agreement': proxy_metrics(valid, valid_prob),
               'nested_cv_model_agreement': proxy_metrics(cv_truth, [r['model_strong_probability'] for r in cv_predictions]),
               'folds': fold_reports, 'interpretation': 'Agreement with deterministic risk rule only; not observed Cheap success.',
               'test': 'locked and not evaluated'}
    write_json(output / 'metrics.json', results)
    metadata = {'method': RUN_METHOD, 'feature_columns': columns, 'feature_version': FEATURE_VERSION,
                'normalization_version': NORMALIZATION_VERSION, 'risk_threshold': RISK_THRESHOLD,
                'weights': WEIGHTS, 'positive_class': 'strong', 'router_classes': [0, 1],
                'router_sha256': digest(models / 'router.pkl'), 'classifier_sha256': digest(models / 'classifier_train_only.joblib'),
                'train_dataset_sha256': digest(data / 'train.json'), 'validation_dataset_sha256': digest(data / 'validation.json'),
                'source_dataset_sha256': raw_hash, 'source_split_sha256': split_hash,
                'train_warnings': train_warnings, 'test_evaluated': False}
    write_json(models / 'manifest.json', metadata)
    (output / 'summary.md').write_text(
        '# Evidence risk Router\n\n'
        'Rule: Evidence=0.65125805*C+0.34874195*E; risk=1-Evidence; risk>0.55062538 chooses Strong. '
        'E=int(has_explicit_error), K=int(n_error_patterns==1). The bundled proxy was trained on D-010.\n\n'
        f'Rule tier counts: {results["rule_counts"]}.\n\n'
        f'Validation model agreement: {results["validation_model_agreement"]}.\n\n'
        f'Nested CV model agreement: {results["nested_cv_model_agreement"]}.\n\n'
        'No Cheap LLM execution or outcome measurement. Held-out test remains locked.\n', encoding='utf-8')
    if digest(dataset) != raw_hash or digest(split_manifest) != split_hash:
        raise RuntimeError('Input changed during run')
    write_json(output / 'run_status.json', {'status': 'completed_training_validation', 'test': 'locked',
                                             'input_unchanged': True, 'cv_coverage_once': True})
    print('Evidence risk Router training completed; test locked.', flush=True)


def predict(text, model_directory, mode='rule'):
    """Use the rule by default; optional ML imitation uses P(Strong)>0.8."""
    if mode not in ('rule', 'ml'):
        raise ValueError('mode must be rule or ml')
    try:
        directory = Path(model_directory)
        manifest = json.loads((directory / 'manifest.json').read_text(encoding='utf-8'))
        if manifest['method'] != RUN_METHOD or manifest['feature_version'] != FEATURE_VERSION or manifest['normalization_version'] != NORMALIZATION_VERSION:
            raise ValueError('Incompatible evidence artifact')
        if digest(directory / 'classifier_train_only.joblib') != manifest['classifier_sha256'] or (mode == 'ml' and digest(directory / 'router.pkl') != manifest['router_sha256']):
            raise ValueError('Artifact hash mismatch')
        classifier = joblib.load(directory / 'classifier_train_only.joblib')
        values, _ = extract_text_features(text)
        values.update(classifier_features(list(classifier.classes_), classifier.predict_proba([text])[0]))
        rule = evidence_routing(values)
        result = {**rule, 'routing_method': RUN_METHOD, 'risk_threshold': RISK_THRESHOLD,
                  'classifier_label': values['classifier_label'], 'classifier_confidence': values['classifier_confidence']}
        if mode == 'ml':
            model = joblib.load(directory / 'router.pkl')
            p = float(strong_probability(model, [values], manifest['feature_columns'])[0])
            result.update(policy_version='D-010', proxy_threshold=PROXY_THRESHOLD, model_strong_probability=p, model_tier='strong' if p > PROXY_THRESHOLD else 'cheap',
                          routing_method='evidence_risk_ml_proxy')
        return result
    except Exception as exc:
        return {'model_tier': 'strong', 'risk_score': None, 'routing_method': 'fallback',
                'reason': 'MODEL_OR_INPUT_UNAVAILABLE', 'error': str(exc)}


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--dataset', type=Path, required=True)
    parser.add_argument('--split-manifest', type=Path, required=True)
    parser.add_argument('--classifier-artifact', type=Path, required=True)
    parser.add_argument('--run-id', required=True)
    args = parser.parse_args()
    run(args.dataset, args.split_manifest, args.classifier_artifact, args.run_id)
