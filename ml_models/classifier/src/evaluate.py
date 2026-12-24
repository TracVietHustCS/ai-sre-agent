"""D-009: evaluate the saved classifier without fitting or changing raw data."""

import argparse
import csv
import hashlib
import json
import platform
from dataclasses import replace
from importlib.metadata import version
from pathlib import Path

import joblib
import numpy as np
from sklearn.metrics import accuracy_score, classification_report, confusion_matrix, f1_score

from src.configuration import DatasetConfig, PROPOSED_DATASET_SCHEMA, load_configured_dataset


TEST_SCHEMA = replace(PROPOSED_DATASET_SCHEMA,
                      nullable=PROPOSED_DATASET_SCHEMA.nullable | {"workload"})
LIMITATIONS = [
    "Exploratory evaluation of user-supplied labels; some labels remain provisional.",
    "Independence from development data and source/template overlap are unverified.",
    "Small test set; results do not establish production performance.",
    "Confidence is uncalibrated; no abstention or threshold selection applied.",
    "Null workload is accepted for test metadata only; not imputed or used as a feature.",
]


def load_test(path):
    rows = load_configured_dataset(DatasetConfig(path=Path(path), schema=TEST_SCHEMA))
    if not rows:
        raise ValueError("Test dataset must contain records")
    if len({row["source_id"] for row in rows}) != len(rows):
        raise ValueError("Test source_id must be unique")
    return rows


def score_model(model, rows):
    labels = [str(label) for label in model.classes_]
    if set(row["label"] for row in rows) - set(labels):
        raise ValueError("Test labels must belong to the saved model label set")
    texts = [row["text"] for row in rows]
    truth = [row["label"] for row in rows]
    predicted = model.predict(texts)
    probabilities = np.asarray(model.predict_proba(texts))
    if (probabilities.shape != (len(rows), len(labels)) or
            not np.isfinite(probabilities).all() or
            (probabilities < 0).any() or (probabilities > 1).any() or
            not np.allclose(probabilities.sum(axis=1), 1)):
        raise ValueError("Invalid model probabilities")
    lookup = {label: index for index, label in enumerate(labels)}
    predictions = [dict(source_id=row["source_id"], incident_id=row["incident_id"],
                        workload=row["workload"], true_label=row["label"],
                        predicted_label=str(pred), correct=bool(row["label"] == pred),
                        confidence=float(probabilities[i, lookup[str(pred)]]))
                   for i, (row, pred) in enumerate(zip(rows, predicted))]
    result = dict(samples=len(rows), correct=sum(row["correct"] for row in predictions),
                  accuracy=float(accuracy_score(truth, predicted)),
                  macro_f1=float(f1_score(truth, predicted, labels=labels,
                                         average="macro", zero_division=0)),
                  coverage=1.0, labels=labels, zero_division=0,
                  classification_report=classification_report(
                      truth, predicted, labels=labels, output_dict=True, zero_division=0),
                  confusion_matrix=confusion_matrix(truth, predicted, labels=labels).tolist(),
                  limitations=LIMITATIONS)
    return result, predictions, probabilities


def write_json(path, value):
    path.write_text(json.dumps(value, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")


def write_csv(path, fields, rows):
    with path.open("w", encoding="utf-8", newline="") as stream:
        writer = csv.DictWriter(stream, fieldnames=fields)
        writer.writeheader()
        writer.writerows(rows)


def run(dataset, model_path, output_dir):
    dataset, model_path, out = Path(dataset), Path(model_path), Path(output_dir)
    if out.exists():
        raise FileExistsError("Output directory must be new")
    originals = {path: path.read_bytes() for path in (dataset, model_path)}
    rows = load_test(dataset)
    model = joblib.load(model_path)  # Trusted local D-008 artifact only.
    result, predictions, probabilities = score_model(model, rows)
    if any(path.read_bytes() != original for path, original in originals.items()):
        raise RuntimeError("Input changed during evaluation")
    out.mkdir(parents=True, exist_ok=False)
    write_json(out / "metrics.json", result)
    write_json(out / "config.json", dict(
        decision="D-009", evaluation="exploratory supplied-label test",
        dataset=str(dataset), model=str(model_path),
        sha256={str(p): hashlib.sha256(b).hexdigest() for p, b in originals.items()},
        nullable=sorted(TEST_SCHEMA.nullable), fit_performed=False,
        threshold=None, preprocessing="unchanged saved pipeline",
        python=platform.python_version(),
        packages={name: version(name) for name in ("numpy", "scikit-learn", "joblib")},
        null_workload_source_ids=[r["source_id"] for r in rows if r["workload"] is None]))
    fields = list(predictions[0])
    write_csv(out / "predictions.csv", fields, predictions)
    write_csv(out / "errors.csv", fields, [r for r in predictions if not r["correct"]])
    labels = result["labels"]
    write_csv(out / "probabilities.csv", ["source_id", *labels],
              [dict(source_id=r["source_id"], **dict(zip(labels, map(float, p))))
               for r, p in zip(rows, probabilities)])
    write_csv(out / "per_class_metrics.csv", ["label", "precision", "recall", "f1-score", "support"],
              [dict(label=label, **result["classification_report"][label]) for label in labels])
    write_csv(out / "confusion_matrix.csv", ["true_label", *labels],
              [dict(true_label=label, **dict(zip(labels, counts)))
               for label, counts in zip(labels, result["confusion_matrix"])])
    summary = ["# Exploratory test — D-009", "",
               f"Correct: {result['correct']}/{result['samples']}",
               f"Accuracy: {result['accuracy']:.6f}", f"Macro-F1: {result['macro_f1']:.6f}",
               "Coverage: 100%; no abstention. All saved model classes included; zero_division=0.",
               "", "Model and raw dataset unchanged. No fit, calibration or threshold tuning.",
               "", "## Limitations", "", *[f"- {item}" for item in LIMITATIONS],
               "", "See predictions.csv, errors.csv, per_class_metrics.csv and confusion_matrix.csv."]
    (out / "summary.md").write_text("\n".join(summary) + "\n", encoding="utf-8")
    return result


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--dataset", type=Path, required=True)
    parser.add_argument("--model", type=Path, required=True)
    parser.add_argument("--output-dir", type=Path, required=True)
    args = parser.parse_args()
    result = run(args.dataset, args.model, args.output_dir)
    print(json.dumps({key: result[key] for key in ("samples", "correct", "accuracy", "macro_f1")}))
