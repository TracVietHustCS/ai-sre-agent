# Evidence Risk Router handoff

## Routing policy

For each pre-route incident text, compute Classifier label/probabilities, then the Router features. The authoritative rule is:

```text
E = int(has_explicit_error)
evidence_score = 0.65125805*classifier_confidence + 0.34874195*E
risk_score = 1 - evidence_score
risk_score > 0.55062538  -> strong
otherwise         -> cheap
```

Exactly 0.55062538 selects Cheap. Grouped cross-validation routed 28 of 80 Hard cases to Cheap. No LLM outcomes were measured.

## D-011 runtime

- `src/evidence_router.py` computes risk and exposes `predict()`.
- `src/features.py` extracts evidence and classifier confidence.
- `src/modeling.py` and `src/__init__.py` support loading the paired classifier.
- The model directory contains `classifier_train_only.joblib` and `manifest.json`.
- `requirements.txt` lists dependencies.

## Inference

Run from this directory so its local `src` package resolves:

```python
from pathlib import Path
from src.evidence_router import predict

text = Path("incident.txt").read_text(encoding="utf-8")
result = predict(text, "models/2026-12-25_evidence_risk_v1")
print(result["risk_score"], result["model_tier"])
```

## SRE_AI integration

Copy `src/evidence_router.py` into `ml_models/router/src/`. The backend supplies confidence from classifier V5. Validate that combination separately because D-011 was fitted using the paired classifier.
