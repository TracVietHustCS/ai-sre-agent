# Issue Classifier handoff

## What this model does

It accepts one non-empty Kubernetes incident text and returns a root-cause category with its predicted probability. The trained artifact is the D-008 TF-IDF plus Logistic Regression pipeline, refit on 1815 development records. Probabilities are not calibrated confidence guarantees.

## File guide

`src/preprocessing.py` is required at inference because the saved pipeline refers to its `normalize_texts` function. `src/__init__.py` marks this directory as the `src` Python package.

The remaining `src` files support training and data audits; they are not called by prediction:

- `configuration.py`: dataset schema/configuration and loader.
- `data_foundation.py`: common dataset integrity and metadata checks.
- `train.py`: TF-IDF/Logistic Regression group-CV training and artifact export.
- `evaluate.py`: evaluate a saved classifier against a supplied labeled dataset.
- `metadata_audit.py`: inspect dataset metadata completeness and distributions.
- `incident_id_audit.py`: check incident/source ID consistency.
- `leakage_audit.py`: inspect exact and near-duplicate text across groups.

Model files:

- `models/2026-12-23_sgkf_baseline/classifier.joblib`: trained inference pipeline; required.
- `models/2026-12-23_sgkf_baseline/metadata.json`: model, data and training provenance; useful for audit, not loaded by the inference snippet.
- `models/2026-12-23_sgkf_baseline/requirements.txt`: versions used for this artifact.
- `models/2026-12-23_sgkf_baseline/README.md`: original artifact notes.

Tests explain and check individual behavior; they are not imported at runtime:

- `tests/test_training.py`: training and model serialization behavior.
- `tests/test_evaluation.py`: evaluation input and metric behavior.
- `tests/test_data_foundation.py`: dataset schema/integrity checks.
- `tests/test_metadata_audit.py`: metadata audit behavior.
- `tests/test_incident_id_audit.py`: identifier consistency checks.
- `tests/test_leakage_audit.py`: duplicate/leakage checks.

## Inference

Run from this directory so its local `src` package resolves:

```python
from pathlib import Path
import joblib

model = joblib.load("models/2026-12-23_sgkf_baseline/classifier.joblib")
text = Path("incident.txt").read_text(encoding="utf-8")
probabilities = model.predict_proba([text])[0]
i = probabilities.argmax()
result = {"label": str(model.classes_[i]), "confidence": float(probabilities[i])}
```

Use the same input text convention as training. Do not provide a bare string batch to the pipeline; use a one-element list.
