"""Local offline Router inference; loads only trusted artifacts in a run directory."""
import argparse
import hashlib
import json
import math
from pathlib import Path
import joblib

from src.features import FEATURE_VERSION, NORMALIZATION_VERSION, classifier_features, extract_text_features
from src.labeling import generate_routing_label
from src.modeling import feature_matrix, positive_probability


def load_models(directory, need_router=True):
    directory = Path(directory)
    manifest = json.loads((directory / 'manifest.json').read_text(encoding='utf-8'))
    if manifest['feature_version'] != FEATURE_VERSION or manifest['normalization_version'] != NORMALIZATION_VERSION:
        raise ValueError('Incompatible feature/normalization version')
    for filename, key in [('classifier_train_only.joblib', 'classifier_sha256')] + ([('router.pkl', 'router_sha256')] if need_router else []):
        if hashlib.sha256((directory / filename).read_bytes()).hexdigest() != manifest[key]:
            raise ValueError('Artifact hash mismatch')
    classifier = joblib.load(directory / 'classifier_train_only.joblib')
    router = joblib.load(directory / 'router.pkl') if need_router else None
    return classifier, router, manifest


def route_features(features, router=None, columns=None, threshold=.8, mode='rule', label_threshold=.8):
    if mode not in ('rule', 'ml', 'guarded_ml'):
        raise ValueError('Unknown routing mode')
    if not isinstance(threshold, (int, float)) or isinstance(threshold, bool) or not math.isfinite(threshold) or not 0 <= threshold <= 1:
        raise ValueError('Invalid Router threshold')
    label, reasons = generate_routing_label(features, label_threshold)
    if any(r.startswith('INVALID_OR_MISSING') for r in reasons):
        return {'model_tier': 'strong', 'router_score': None, 'reason': 'INVALID_REQUIRED_FEATURES', 'routing_method': 'fallback'}
    if mode == 'rule':
        return {'model_tier': 'cheap' if label else 'strong', 'router_score': None,
                'reason': ','.join(reasons), 'routing_method': 'rule_heuristic'}
    if router is None:
        return {'model_tier': 'strong', 'router_score': None, 'reason': 'MISSING_ROUTER', 'routing_method': 'fallback'}
    score = float(positive_probability(router, feature_matrix([features], columns))[0])
    if not math.isfinite(score) or not 0 <= score <= 1:
        raise ValueError('Invalid model score')
    choose = score >= threshold
    reason = 'PROXY_SCORE_ABOVE_THRESHOLD' if choose else 'PROXY_SCORE_BELOW_THRESHOLD'
    if mode == 'guarded_ml' and not label:
        choose, reason = False, 'RULE_GUARD_STRONG'
    return {'model_tier': 'cheap' if choose else 'strong', 'router_score': score,
            'router_threshold': threshold, 'reason': reason, 'routing_method': mode + '_heuristic_proxy'}


def predict(text, directory, mode='rule'):
    try:
        clf, router, manifest = load_models(directory, need_router=mode != 'rule')
        text_values, _ = extract_text_features(text)
        values = {**text_values, **classifier_features(list(clf.classes_), clf.predict_proba([text])[0])}
        result = route_features(values, router, manifest['feature_columns'], manifest['router_threshold'], mode, manifest['label_threshold'])
        return {**result, 'classifier_label': values['classifier_label'], 'classifier_confidence': values['classifier_confidence']}
    except Exception as exc:
        # Local serving must fail closed on load, compatibility and model errors.
        return {'model_tier': 'strong', 'router_score': None, 'routing_method': 'fallback',
                'reason': 'MODEL_OR_INPUT_UNAVAILABLE', 'error': str(exc)}


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--models', type=Path, required=True)
    parser.add_argument('--text-file', type=Path, required=True)
    parser.add_argument('--mode', choices=['rule', 'ml', 'guarded_ml'], default='rule')
    args = parser.parse_args()
    print(json.dumps(predict(args.text_file.read_text(encoding='utf-8'), args.models, args.mode), indent=2))
