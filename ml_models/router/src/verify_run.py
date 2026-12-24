"""Independent artifact/provenance checks; never predict on locked test data."""
import argparse
from collections import Counter, defaultdict
import hashlib
import json
from pathlib import Path
import joblib
import numpy as np
from src.features import classifier_features
from src.modeling import feature_matrix, positive_probability


def read(path):
    return json.loads(Path(path).read_text(encoding='utf-8'))


def sha(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def verify(run_id):
    data, out, models = Path('data/processed')/run_id, Path('results')/run_id, Path('models')/run_id
    config = read(out/'config.json')
    manifest = read(models/'manifest.json')
    source = Path(config['source'])
    assert sha(source) == config['source_sha256']
    raw = [json.loads(line) for line in source.read_text(encoding='utf-8-sig').splitlines() if line.strip()]
    originals = {r['source_id']: r for r in raw}
    train, valid = read(data/'train.json'), read(data/'validation.json')
    test = read(data/'test_locked.json')  # Schema/ID integrity only; never sent to any model.
    quarantine = [q['record'] for q in read(data/'quarantine.json')]
    source_fields = set(raw[0])
    all_rows = train + valid + test + quarantine
    assert len(all_rows) == len(raw) == len({r['source_id'] for r in all_rows})
    for row in all_rows:
        assert {k: row[k] for k in source_fields} == originals[row['source_id']]
    assert all(set(r) == source_fields for r in test)
    splits = read(data/'split_manifest.json')
    lookup = {r['source_id']: r for r in splits}
    for field in ('group', 'incident_id', 'scenario_family'):
        locations = defaultdict(set)
        for row in splits:
            key = row['group'] if field == 'group' else originals[row['source_id']][field]
            locations[key].add(row['split'])
        assert all(len(s) == 1 for s in locations.values())
    eligible_source_order = [r for r in raw if r['source_id'] in lookup]
    grouping = read(out/'group_audit.json')
    for pair in grouping['exact_pairs'] + grouping['near_pairs']:
        a, b = pair[:2]
        assert lookup[eligible_source_order[a]['source_id']]['group'] == lookup[eligible_source_order[b]['source_id']]['group']
    for row in train + valid:
        expected = int(row['classifier_confidence'] >= config['label_threshold'] and row['n_error_patterns'] == 1 and row['has_explicit_error'] is True)
        assert row['routing_label'] == expected and row['label_verified'] is False and len(row) == 24
    train_by_id = {r['source_id']: r for r in train}
    seen = []
    for fold in read(out/'classifier_oof_provenance.json'):
        assert not set(fold['fit_source_ids']) & set(fold['predict_source_ids'])
        assert not set(fold['fit_groups']) & set(fold['predict_groups'])
        assert set(fold['fit_source_ids']) | set(fold['predict_source_ids']) == set(train_by_id)
        path = Path(fold['artifact'])
        assert sha(path) == fold['sha256']
        model = joblib.load(path)
        records = [train_by_id[s] for s in fold['predict_source_ids']]
        p = model.predict_proba([r['text'] for r in records])
        for row, probability in zip(records, p):
            computed = classifier_features(list(model.classes_), probability)
            assert computed['classifier_label'] == row['classifier_label']
            for key in ('classifier_confidence', 'confidence_margin', 'prediction_entropy'):
                assert abs(computed[key] - row[key]) < 1e-12
        seen.extend(fold['predict_source_ids'])
    assert Counter(seen) == Counter(train_by_id.keys())
    for fold in read(out/'cv_provenance.json'):
        fit_ids, predict_ids = set(fold['fit_source_ids']), set(fold['predict_source_ids'])
        assert not fit_ids & predict_ids
        assert not {lookup[s]['group'] for s in fit_ids} & {lookup[s]['group'] for s in predict_ids}
        for inner in fold['inner_classifier_folds']:
            inner_fit, inner_predict = set(inner['fit_source_ids']), set(inner['predict_source_ids'])
            assert inner_fit | inner_predict == fit_ids
            assert not inner_fit & inner_predict
            assert not (inner_fit | inner_predict) & predict_ids
            assert not set(inner['fit_groups']) & set(inner['predict_groups'])
    clf = joblib.load(models/'classifier_train_only.joblib')
    p = clf.predict_proba([r['text'] for r in valid])
    np.testing.assert_allclose(p.max(axis=1), [r['classifier_confidence'] for r in valid], atol=1e-12, rtol=0)
    model = joblib.load(models/'router.pkl')
    scores = positive_probability(model, feature_matrix(valid, manifest['feature_columns']))
    predictions = read(out/'validation_predictions.json')
    np.testing.assert_allclose(scores, [r['router_score'] for r in predictions], atol=1e-12, rtol=0)
    counts = Counter((r['routing_label'], int(score >= .8)) for r, score in zip(valid, scores))
    metrics = read(out/'metrics.json')
    for key, pair in [('tn', (0, 0)), ('fp', (0, 1)), ('fn', (1, 0)), ('tp', (1, 1))]:
        assert counts[pair] == metrics['validation_lr'][key]
    cv = read(out/'cv_predictions.json')
    assert Counter(r['source_id'] for r in cv) == Counter(train_by_id.keys())
    cv_counts = Counter((r['routing_label'], int(r['router_score'] >= .8)) for r in cv)
    for key, pair in [('tn', (0, 0)), ('fp', (0, 1)), ('fn', (1, 0)), ('tp', (1, 1))]:
        assert cv_counts[pair] == metrics['nested_cv']['pooled'][key]
    for file, key in [('router.pkl', 'router_sha256'), ('classifier_train_only.joblib', 'classifier_sha256')]:
        assert sha(models/file) == manifest[key]
    assert sha(data/'split_manifest.json') == manifest['split_sha256']
    for file, key in [('train.json', 'train_dataset_sha256'), ('validation.json', 'validation_dataset_sha256')]:
        assert sha(data/file) == manifest[key]
    report = {'passed': True, 'source_records_accounted': len(raw), 'train': len(train), 'validation': len(valid),
              'test_locked': len(test), 'quarantine': len(quarantine), 'source_unchanged': True,
              'original_fields_preserved': True, 'group_incident_family_overlap_zero': True,
              'audited_duplicate_pairs_grouped': True, 'train_labels_independently_recomputed': True,
              'saved_classifier_oof_probabilities_reproduced': True, 'nested_cv_fit_predict_disjoint': True,
              'saved_router_validation_scores_reproduced': True, 'confusion_counts_independently_verified': True,
              'artifact_and_dataset_hashes_match': True, 'test_schema_only_no_predictions': True}
    write = out/'independent_verification.json'
    write.write_text(json.dumps(report, indent=2) + '\n', encoding='utf-8')
    print(json.dumps(report, indent=2))


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--run-id', required=True)
    verify(parser.parse_args().run_id)
