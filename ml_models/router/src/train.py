"""Reproducible Router dataset, nested group CV, training and validation.

Test records are exported locked, with no classifier features or targets.
Run from Router: python -B -m src.train --source ... --run-id ...
"""
import argparse
from collections import Counter
import hashlib
import json
from pathlib import Path
import platform
import sys
import traceback
import warnings

import joblib
import numpy as np
import sklearn
from sklearn.exceptions import ConvergenceWarning
from threadpoolctl import threadpool_limits

from src.evaluation import metrics
from src.features import FEATURE_COLUMNS, FEATURE_VERSION, NORMALIZATION_VERSION, POST_ROUTE, classifier_features, extract_text_features
from src.labeling import LABEL_METHOD, LABEL_THRESHOLD, generate_routing_label
from src.modeling import classifier_pipeline, feature_matrix, positive_probability, router_pipeline
from src.splitting import connected_groups, cv_folds, stratified_partition


def digest(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def write_json(path, value):
    Path(path).write_text(json.dumps(value, indent=2, ensure_ascii=False, allow_nan=False) + '\n', encoding='utf-8')


def fit_checked(model, x, y):
    with warnings.catch_warnings(record=True) as caught:
        warnings.simplefilter('always')
        model.fit(x, y)
    messages = [{'category': w.category.__name__, 'message': str(w.message)} for w in caught]
    if any(issubclass(w.category, ConvergenceWarning) for w in caught):
        raise ValueError('Convergence failure: ' + str(messages))
    return messages


def qualify(rows):
    kept, quarantine = [], []
    expected = {'text', 'label', 'source_id', 'incident_id', 'scenario_family', 'variant_id', 'workload'}
    counts = Counter(r.get('source_id') for r in rows)
    for line, row in enumerate(rows, 1):
        reasons = []
        if set(row) != expected:
            reasons.append('SOURCE_SCHEMA_MISMATCH')
        for k in ('text', 'label', 'source_id', 'incident_id', 'scenario_family'):
            if not isinstance(row.get(k), str) or not row[k].strip():
                reasons.append('MISSING_OR_INVALID_' + k.upper())
        for k in ('variant_id', 'workload'):
            if row.get(k) is not None and (not isinstance(row[k], str) or not row[k].strip()):
                reasons.append('INVALID_' + k.upper())
        if counts[row.get('source_id')] != 1:
            reasons.append('DUPLICATE_SOURCE_ID')
        if isinstance(row.get('text'), str) and POST_ROUTE.search(row['text']):
            reasons.append('POST_ROUTE_OR_ANSWER_MARKER')
        if reasons:
            quarantine.append({'source_line': line, 'reasons': reasons, 'record': row})
        else:
            kept.append(row)
    return kept, quarantine


def text_features(rows):
    features, evidence = [], []
    for r in rows:
        values, audit = extract_text_features(r['text'])
        features.append(values)
        evidence.append({'source_id': r['source_id'], **audit})
    return features, evidence


def annotate(rows, probabilities, classes, extracted, split, mode, label_threshold=LABEL_THRESHOLD):
    labeled = []
    for row, p, feature in zip(rows, probabilities, extracted, strict=True):
        result = {**row, **feature, **classifier_features(classes, p)}
        label, reasons = generate_routing_label(result, label_threshold)
        method = LABEL_METHOD if label_threshold == LABEL_THRESHOLD else 'multi_condition_heuristic_v2_confidence_050'
        result.update(routing_label=label, label_method=method, label_threshold=label_threshold,
                      label_verified=False, label_reasons=reasons, classifier_prediction_mode=mode, split=split)
        if len(result) != 24:
            raise ValueError('Expected exactly 24 fields with source_id adapter')
        labeled.append(result)
    return labeled


def oof_classifier(rows, groups, extracted, save_dir=None, prefix='classifier', label_threshold=LABEL_THRESHOLD):
    y = np.array([r['label'] for r in rows])
    texts = np.array([r['text'] for r in rows], dtype=object)
    classes = sorted(set(y))
    if len(classes) < 2:
        raise ValueError('Classifier requires at least two classes')
    probabilities = np.full((len(rows), len(classes)), np.nan)
    folds = cv_folds(y, groups, folds=5, seed=42)
    provenance = []
    for fold, (fit, predict) in enumerate(folds, 1):
        model = classifier_pipeline()
        warn = fit_checked(model, texts[fit], y[fit])
        if list(model.classes_) != classes:
            raise ValueError('Classifier class ordering/coverage mismatch')
        probabilities[predict] = model.predict_proba(texts[predict])
        item = {'fold': fold, 'fit_source_ids': [rows[i]['source_id'] for i in fit],
                'predict_source_ids': [rows[i]['source_id'] for i in predict],
                'fit_groups': sorted({groups[i] for i in fit}),
                'predict_groups': sorted({groups[i] for i in predict}), 'warnings': warn}
        if save_dir is not None:
            artifact = save_dir / f'{prefix}_fold_{fold}.joblib'
            joblib.dump(model, artifact)
            item.update(artifact=str(artifact), sha256=digest(artifact))
        provenance.append(item)
    if not np.isfinite(probabilities).all():
        raise ValueError('Incomplete OOF predictions')
    return annotate(rows, probabilities, classes, extracted, 'train', 'out_of_fold', label_threshold), provenance


def fit_router(records):
    labels = [r['routing_label'] for r in records]
    if set(labels) != {0, 1}:
        raise ValueError('Router train has only one target class; threshold unchanged')
    model, columns = router_pipeline(records)
    warn = fit_checked(model, feature_matrix(records, columns), labels)
    return model, columns, warn


def nested_cv(rows, groups, extracted, reference_targets, out, label_threshold=LABEL_THRESHOLD):
    """Refit upstream classifier inside every Router fold, including inner OOF.

    Validation targets are fold-specific weak labels. Never claim fixed-target
    generalization or empirical LLM success from these CV metrics.
    """
    reports, predictions, provenance = [], [], []
    splits = cv_folds(reference_targets, groups, folds=5, seed=42)
    for fold, (train, valid) in enumerate(splits, 1):
        train_rows, valid_rows = [rows[i] for i in train], [rows[i] for i in valid]
        train_groups = [groups[i] for i in train]
        train_text = [extracted[i] for i in train]
        valid_text = [extracted[i] for i in valid]
        labeled_train, inner = oof_classifier(train_rows, train_groups, train_text, label_threshold=label_threshold)
        clf = classifier_pipeline()
        warn = fit_checked(clf, [r['text'] for r in train_rows], [r['label'] for r in train_rows])
        probs = clf.predict_proba([r['text'] for r in valid_rows])
        labeled_valid = annotate(valid_rows, probs, list(clf.classes_), valid_text, 'validation', 'held_out', label_threshold)
        router, columns, router_warn = fit_router(labeled_train)
        scores = positive_probability(router, feature_matrix(labeled_valid, columns))
        targets = [r['routing_label'] for r in labeled_valid]
        report = {'fold': fold, 'train': len(train), 'validation': len(valid),
                  'train_target_counts': dict(Counter(r['routing_label'] for r in labeled_train)),
                  'metrics': metrics(targets, scores), 'warnings': warn + router_warn}
        reports.append(report)
        for r, score in zip(labeled_valid, scores):
            predictions.append({'source_id': r['source_id'], 'fold': fold,
                                'routing_label': r['routing_label'], 'router_score': float(score)})
        provenance.append({'fold': fold, 'fit_source_ids': [r['source_id'] for r in train_rows],
                           'predict_source_ids': [r['source_id'] for r in valid_rows], 'inner_classifier_folds': inner})
        write_json(out / 'cv_progress.json', reports)
        write_json(out / 'cv_provenance.json', provenance)
        print(f'Nested Router CV fold {fold}/5 finished: {len(train)} train / {len(valid)} validation', flush=True)
    write_json(out / 'cv_predictions.json', predictions)
    return {'status': 'completed', 'folds': reports,
            'pooled': metrics([r['routing_label'] for r in predictions], [r['router_score'] for r in predictions]),
            'interpretation': 'Nested end-to-end group CV with fold-specific heuristic targets; classifier features refitted within each outer fold.'}


def run(source, run_id, label_threshold=LABEL_THRESHOLD):
    if label_threshold not in (LABEL_THRESHOLD, 0.5):
        raise ValueError('Only the approved 0.8 baseline and 0.5 comparison are supported')
    if not run_id or any(c not in 'abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789-_' for c in run_id):
        raise ValueError('Use a simple run ID')
    out, data, models = Path('results') / run_id, Path('data/processed') / run_id, Path('models') / run_id
    if any(p.exists() for p in (out, data, models)):
        raise FileExistsError('Run directories already exist; preserve previous work')
    for p in (out, data, models):
        p.mkdir(parents=True)
    source_hash = digest(source)
    try:
        raw = [json.loads(line) for line in Path(source).read_text(encoding='utf-8-sig').splitlines() if line.strip()]
        rows, quarantine = qualify(raw)
        write_json(data / 'quarantine.json', quarantine)
        print(f'Source {len(raw)}; eligible {len(rows)}; quarantined {len(quarantine)}. Building groups.', flush=True)
        groups, group_audit = connected_groups(rows)
        assignments, buckets = stratified_partition(rows, groups)
        manifest = [{'source_id': r['source_id'], 'group': g, 'split': s, 'bucket': b}
                    for r, g, s, b in zip(rows, groups, assignments, buckets)]
        write_json(data / 'split_manifest.json', manifest)
        write_json(out / 'group_audit.json', group_audit)
        partition = {s: [i for i, v in enumerate(assignments) if v == s] for s in ('train', 'validation', 'test')}
        audit = {'source_records': len(raw), 'eligible_records': len(rows), 'quarantine_records': len(quarantine),
                 'quarantine_reasons': dict(Counter(reason for q in quarantine for reason in q['reasons'])),
                 'groups': len(set(groups)), 'group_overlap': 0,
                 'split_counts': {s: len(ix) for s, ix in partition.items()},
                 'split_groups': {s: len({groups[i] for i in ix}) for s, ix in partition.items()},
                 'split_fractions': {s: len(ix)/len(rows) for s, ix in partition.items()},
                 'source_label_counts_by_split': {s: dict(Counter(rows[i]['label'] for i in ix)) for s, ix in partition.items()},
                 'stratification': 'Original classifier labels used before weak targets exist; 20 SGKF buckets allocated 14/3/3, fixed seed42.',
                 'test_status': 'locked raw records only; no features, targets, predictions or metrics'}
        write_json(out / 'data_audit.json', audit)
        config = {'decision': 'D-006', 'source': str(Path(source).resolve()), 'source_sha256': source_hash,
                  'split_sha256': digest(data / 'split_manifest.json'), 'seed': 42, 'split_target': [.7, .15, .15],
                  'grouping': 'connected components of incident/family/source/normalized exact/word-bigram Jaccard >0.90',
                  'classifier_oof_folds': 5, 'router_nested_cv_folds': 5, 'label_threshold': label_threshold,
                  'router_threshold': .8, 'threshold_selection': 'fixed task default; validation sweep diagnostic only',
                  'classifier': {'tfidf_ngram_range': [1, 2], 'LR_C': 1, 'L2': True, 'class_weight': 'balanced', 'max_iter': 1000, 'seed': 0},
                  'router': {'LR_C': 1, 'L2': True, 'class_weight': None, 'max_iter': 2000, 'seed': 42},
                  'feature_version': FEATURE_VERSION, 'normalization': NORMALIZATION_VERSION,
                  'versions': {'python': platform.python_version(), 'sklearn': sklearn.__version__, 'numpy': np.__version__, 'joblib': joblib.__version__},
                  'code_sha256': {p.name: digest(p) for p in Path('src').glob('*.py')}, 'command': sys.argv}
        write_json(out / 'config.json', config)
        write_json(data / 'test_locked.json', [rows[i] for i in partition['test']])
        train = [rows[i] for i in partition['train']]
        valid = [rows[i] for i in partition['validation']]
        train_groups = [groups[i] for i in partition['train']]
        train_features, train_evidence = text_features(train)
        valid_features, valid_evidence = text_features(valid)
        write_json(out / 'pattern_audit.json', train_evidence + valid_evidence)
        print(f'Frozen split: {audit["split_counts"]}; {len(set(groups))} groups. Generating OOF.', flush=True)
        with threadpool_limits(limits=1):
            labeled_train, provenance = oof_classifier(train, train_groups, train_features, models, label_threshold=label_threshold)
            write_json(out / 'classifier_oof_provenance.json', provenance)
            clf = classifier_pipeline()
            classifier_warnings = fit_checked(clf, [r['text'] for r in train], [r['label'] for r in train])
            labeled_valid = annotate(valid, clf.predict_proba([r['text'] for r in valid]), list(clf.classes_), valid_features, 'validation', 'held_out', label_threshold)
            joblib.dump(clf, models / 'classifier_train_only.joblib')
            write_json(data / 'train.json', labeled_train)
            write_json(data / 'validation.json', labeled_valid)
            write_json(data / 'router_dataset.json', labeled_train + labeled_valid)
            audit['target_counts'] = {s: dict(Counter(r['routing_label'] for r in dataset)) for s, dataset in [('train', labeled_train), ('validation', labeled_valid)]}
            audit['missing_features'] = {s: {k: sum(r[k] is None for r in dataset) for k in FEATURE_COLUMNS} for s, dataset in [('train', labeled_train), ('validation', labeled_valid)]}
            audit['label_reasons'] = {s: dict(Counter(reason for r in dataset for reason in r['label_reasons'])) for s, dataset in [('train', labeled_train), ('validation', labeled_valid)]}
            write_json(out / 'data_audit.json', audit)
            print(f'Generated real weak labels: {audit["target_counts"]}', flush=True)
            router, columns, router_warnings = fit_router(labeled_train)
            scores = positive_probability(router, feature_matrix(labeled_valid, columns))
            targets = [r['routing_label'] for r in labeled_valid]
            result = {'interpretation': 'Agreement with heuristic labels only; no measured LLM accuracy or cost savings.',
                      'validation_lr': metrics(targets, scores),
                      'validation_rule': metrics(targets, [generate_routing_label(r, label_threshold)[0] for r in labeled_valid]),
                      'validation_confidence_only': metrics(targets, [int(r['classifier_confidence'] >= label_threshold) for r in labeled_valid]),
                      'test': 'not evaluated; explicit final-test approval required'}
            write_json(out / 'validation_predictions.json', [{'source_id': r['source_id'], 'routing_label': r['routing_label'], 'router_score': float(s)} for r, s in zip(labeled_valid, scores)])
            write_json(out / 'threshold_sweep.json', [metrics(targets, scores, threshold=t) for t in [.5, .6, .7, .8, .85, .9, .95]])
            joblib.dump(router, models / 'router.pkl')
            restored = joblib.load(models / 'router.pkl')
            np.testing.assert_allclose(scores, positive_probability(restored, feature_matrix(labeled_valid, columns)), atol=1e-12, rtol=0)
            try:
                result['nested_cv'] = nested_cv(train, train_groups, train_features, [r['routing_label'] for r in labeled_train], out, label_threshold)
            except ValueError as exc:
                result['nested_cv'] = {'status': 'blocked', 'reason': str(exc)}
                print(f'Nested CV blocked: {exc}', flush=True)
            write_json(out / 'metrics.json', result)
        unchanged = digest(source) == source_hash
        if not unchanged:
            raise RuntimeError('Source changed during training')
        metadata = {'feature_columns': columns, 'dropped_all_missing_features': [k for k in FEATURE_COLUMNS if k not in columns],
                    'label_method': labeled_train[0]['label_method'], 'label_threshold': label_threshold, 'label_verified': False,
                    'router_threshold': .8, 'threshold_selected': False, 'router_classes': [int(v) for v in router.classes_],
                    'feature_version': FEATURE_VERSION, 'normalization_version': NORMALIZATION_VERSION,
                    'source_sha256': source_hash, 'split_sha256': config['split_sha256'],
                    'train_dataset_sha256': digest(data / 'train.json'), 'validation_dataset_sha256': digest(data / 'validation.json'),
                    'router_sha256': digest(models / 'router.pkl'), 'classifier_sha256': digest(models / 'classifier_train_only.joblib'),
                    'versions': config['versions'], 'classifier_warnings': classifier_warnings, 'router_warnings': router_warnings,
                    'test_evaluated': False, 'purpose': 'offline heuristic proxy; not production acceptance', 'config': config}
        write_json(models / 'manifest.json', metadata)
        write_json(out / 'verification.json', {'raw_unchanged': unchanged, 'save_reload_probabilities_equal': True,
                   'group_overlap': 0, 'oof_coverage_once': True, 'test_not_predicted': True,
                   'train_records': len(labeled_train), 'validation_records': len(labeled_valid)})
        status = 'completed_training_validation' if result['nested_cv']['status'] == 'completed' else 'trained_cv_blocked'
        write_json(out / 'run_status.json', {'status': status, 'test': 'locked', 'final_evaluation': 'pending explicit approval'})
        (out / 'summary.md').write_text('\n'.join([
            '# Router training report', '', f'Status: {status}. Test remains locked.',
            f'Source {len(raw)}, eligible {len(rows)}, quarantine {len(quarantine)}.',
            f'Splits: {audit["split_counts"]}; groups: {audit["split_groups"]}.',
            f'Weak target counts: {audit["target_counts"]}.',
            f'Validation LR at fixed 0.8: {result["validation_lr"]}.',
            f'Nested group CV status: {result["nested_cv"]["status"]}.',
            'Router models agreement with the three-condition heuristic, not Cheap LLM success.',
            'Regex coverage is conservative and source provenance has not been independently verified.',
            'Possible undetected post-fix text and similarity below the fixed grouping threshold remain limitations.',
            'Threshold sweep is diagnostic only. No hyperparameter search, resampling or API calls.',
            'A final test evaluation requires separate explicit approval; do not use it for tuning.',
        ]) + '\n', encoding='utf-8')
        print(f'Completed {status}; source unchanged; test locked.', flush=True)
    except BaseException as exc:
        write_json(out / 'run_status.json', {'status': 'failed_or_blocked', 'error': str(exc), 'traceback': traceback.format_exc(), 'source_unchanged': digest(source) == source_hash})
        raise


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--source', type=Path, required=True)
    parser.add_argument('--run-id', required=True)
    parser.add_argument('--label-confidence-threshold', type=float, default=LABEL_THRESHOLD)
    args = parser.parse_args()
    run(args.source, args.run_id, args.label_confidence_threshold)
