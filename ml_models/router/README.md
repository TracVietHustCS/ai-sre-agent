# Evidence Risk Router handoff

## Routing policy

For each pre-route incident text, compute Classifier label/probabilities, then the Router features. The authoritative rule is:

```text
E = int(has_explicit_error)
K = int(n_error_patterns == 1)
evidence_score = 0.25*classifier_confidence + 0.15*confidence_margin + 0.45*E + 0.15*K
risk_score = 1 - evidence_score
risk_score > 0.8  -> strong
otherwise         -> cheap
```

Exactly `risk_score == 0.8` selects Cheap. The optional fitted Logistic Regression imitates this formula and may disagree; use `mode="rule"` for the exact policy. Its agreement metrics measure imitation of the rule, not LLM success.

## File guide

Runtime files:

- `src/evidence_router.py`: computes the exact risk rule; optionally runs the fitted imitation model; exposes `predict()`.
- `src/features.py`: extracts pattern, event and resource features and derives classifier confidence/margin/entropy.
- `src/modeling.py`: defines the fixed Logistic Regression pipeline and feature matrix; required by the saved upstream classifier artifact.
- `src/labeling.py`: historical binary heuristic label helper used by the older pipeline; not used by D-010 inference.
- `src/__init__.py`: marks the local `src` package used by saved artifacts.

Training and report files, included for provenance and future maintenance:

- `src/train.py`: original binary heuristic dataset/training pipeline and shared helpers imported by `evidence_router.py`.
- `src/splitting.py`: incident/group split and StratifiedGroupKFold utilities.
- `src/evaluation.py`: metrics for the historical binary weak-label Router.
- `src/difficulty.py`: separate historical three-class Difficulty experiment; not used by D-010 inference.
- `src/prepare_candidates.py`: lossless source dataset intake exporter.
- `src/verify_run.py`: independent checks for historical training runs.
- `src/report.py`: exports reports/charts from historical run outputs.

Model files:

- `models/2026-12-25_evidence_risk_v1/router.pkl`: fitted Router imitation model; required only for `mode="ml"`.
- `models/2026-12-25_evidence_risk_v1/classifier_train_only.joblib`: upstream classifier paired with this Router; required for either inference mode.
- `models/2026-12-25_evidence_risk_v1/manifest.json`: feature/version metadata and hashes; required by `predict()`.
- `requirements.txt`: package versions for the Router workspace.

Tests are not imported at runtime:

- `tests/test_evidence_router.py`: D-010 formula, boundary and validation behavior.
- `tests/test_predict.py`: historical Router inference/fallback behavior.
- `tests/test_dataset_features.py`: feature extraction and weak-label rules.
- `tests/test_training.py`: historical splitting, OOF and pipeline behavior.
- `tests/test_difficulty.py`: separate historical Difficulty model behavior.

## Inference

Run from this directory so its local `src` package resolves:

```python
from pathlib import Path
from src.evidence_router import predict

text = Path("incident.txt").read_text(encoding="utf-8")
rule_result = predict(text, "models/2026-12-25_evidence_risk_v1")
proxy_result = predict(text, "models/2026-12-25_evidence_risk_v1", mode="ml")
```

The rule result contains `evidence_score`, `risk_score`, and `model_tier`. The ML mode adds `model_strong_probability`; it applies strict `>0.8` to that probability. Missing or incompatible artifacts fail closed to Strong.

## Runtime notes

The artifact includes its own upstream Classifier pipeline, so it can run without the separate Classifier artifact. If both are used in one backend process, do not put both handoff `src` directories on the same Python import path: both are named `src`, and the pickle references `src.*`. Give the packages distinct names and update serialized model loading/import compatibility as part of backend integration, or isolate them in separate processes.
