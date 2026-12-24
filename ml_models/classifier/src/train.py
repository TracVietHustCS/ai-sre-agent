"""Fixed D-008 exploratory experiment; no tuning or held-out test evaluation.

Run from the classifier workspace with python -B -m src.train --help.
"""
from __future__ import annotations

import argparse
import csv
import hashlib
import json
import platform
import sys
import time
import traceback
import warnings
from collections import Counter, defaultdict
from dataclasses import replace
from datetime import datetime, timezone
from pathlib import Path

import joblib
import numpy as np
import scipy
import sklearn
from sklearn.dummy import DummyClassifier
from sklearn.exceptions import ConvergenceWarning
from sklearn.feature_extraction.text import TfidfVectorizer
from sklearn.linear_model import LogisticRegression
from sklearn.metrics import accuracy_score, classification_report, confusion_matrix, f1_score
from sklearn.model_selection import StratifiedGroupKFold
from sklearn.pipeline import Pipeline
from sklearn.preprocessing import FunctionTransformer
from sklearn.utils.class_weight import compute_class_weight
from threadpoolctl import threadpool_limits

from src.configuration import DatasetConfig, PROPOSED_DATASET_SCHEMA, load_configured_dataset
from src.leakage_audit import token_bigrams
from src.preprocessing import normalize_texts


LABELS = sorted([
    "IMAGE_NOT_FOUND", "IMAGE_PULL_AUTH", "BAD_COMMAND_OR_ARGS", "MISSING_CONFIG",
    "MISSING_SECRET", "PROBE_FAILURE", "OOM_KILLED", "CPU_OR_MEMORY_PRESSURE",
    "SCHEDULING_CONSTRAINT", "VOLUME_MOUNT_OR_PVC", "SERVICE_SELECTOR_OR_PORT",
    "DNS_FAILURE", "NETWORK_POLICY", "RBAC_FORBIDDEN", "APP_DEPENDENCY_FAILURE",
])
EXPERIMENT_SCHEMA = replace(
    PROPOSED_DATASET_SCHEMA,
    nullable=frozenset({"variant_id", "scenario_family", "workload"}),
)


def sha256(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def json_value(value):
    if isinstance(value, np.generic):
        return value.item()
    if isinstance(value, np.ndarray):
        return value.tolist()
    if isinstance(value, (Path, type)) or callable(value):
        return str(value) if isinstance(value, Path) else f"{value.__module__}.{value.__qualname__}"
    raise TypeError(f"Not JSON serializable: {type(value)}")


def write_json(path, value):
    Path(path).write_text(json.dumps(value, indent=2, ensure_ascii=False, default=json_value) + "\n", encoding="utf-8")


def write_csv(path, fieldnames, rows):
    with Path(path).open("w", encoding="utf-8", newline="") as f:
        writer = csv.DictWriter(f, fieldnames=fieldnames)
        writer.writeheader()
        writer.writerows(rows)


def load_inputs(dataset, manifest):
    rows = load_configured_dataset(DatasetConfig(path=Path(dataset), schema=EXPERIMENT_SCHEMA))
    if not rows:
        raise ValueError("Dataset is empty")
    if set(r["label"] for r in rows) != set(LABELS):
        raise ValueError("Dataset label set differs from D-008's 15 classes")
    with Path(manifest).open(encoding="utf-8-sig", newline="") as f:
        entries = list(csv.DictReader(f))
    required = {"source_id", "split_group", "fold"}
    if not entries or any(not required <= set(r) or any(not r[k] for k in required) for r in entries):
        raise ValueError("Manifest requires non-empty source_id, split_group and original fold")
    mapping = {r["source_id"]: r for r in entries}
    ids = [r["source_id"] for r in rows]
    if len(mapping) != len(entries) or len(set(ids)) != len(ids) or set(mapping) != set(ids):
        raise ValueError("Dataset/manifest must join 1:1 by source_id")
    return rows, np.array([mapping[s]["split_group"] for s in ids]), [mapping[s]["fold"] for s in ids]


def build_folds(labels, groups, n_splits=5, seed=0):
    y, groups = np.asarray(labels), np.asarray(groups)
    if len(y) != len(groups) or len(set(groups)) < n_splits:
        raise ValueError("Insufficient groups or mismatched inputs")
    splitter = StratifiedGroupKFold(n_splits=n_splits, shuffle=True, random_state=seed)
    splits = list(splitter.split(np.zeros(len(y)), y, groups))
    assignments = np.zeros(len(y), dtype=int)
    counts = np.zeros(len(y), dtype=int)
    for fold, (train, valid) in enumerate(splits, 1):
        if set(groups[train]) & set(groups[valid]):
            raise ValueError("Group leakage")
        if set(y[train]) != set(y) or set(y[valid]) != set(y):
            raise ValueError("A fold lacks one or more classes; no fallback/retry permitted")
        counts[valid] += 1
        assignments[valid] = fold
    if not np.all(counts == 1):
        raise ValueError("Each record must occur exactly once in validation")
    return splits, assignments


def make_pipeline():
    # sklearn 1.10: alpha = 1 / C, l1_ratio=0 selects L2 (local API verified).
    return Pipeline([
        ("normalize", FunctionTransformer(normalize_texts, validate=False)),
        ("tfidf", TfidfVectorizer(
            analyzer="word", ngram_range=(1, 2), min_df=1, max_df=1.0,
            max_features=None, lowercase=True, token_pattern=r"(?u)\b\w\w+\b",
            stop_words=None, strip_accents=None, binary=False, norm="l2",
            use_idf=True, smooth_idf=True, sublinear_tf=False, dtype=np.float64,
        )),
        ("classifier", LogisticRegression(
            alpha=1.0, l1_ratio=0.0, solver="lbfgs", class_weight="balanced",
            max_iter=1000, tol=1e-4, fit_intercept=True, random_state=0,
            warm_start=False,
        )),
    ])


def metrics(y, prediction, labels):
    return {
        "samples": len(y),
        "accuracy": float(accuracy_score(y, prediction)),
        "macro_f1": float(f1_score(y, prediction, labels=labels, average="macro", zero_division=0)),
        "classification_report": classification_report(y, prediction, labels=labels, output_dict=True, zero_division=0),
        "confusion_matrix": confusion_matrix(y, prediction, labels=labels).tolist(),
    }


def fit_fold(texts, labels, train, valid):
    """Fit all learned transformations on train only, then predict validation."""
    texts, y = np.asarray(texts, dtype=object), np.asarray(labels)
    if set(train) & set(valid):
        raise ValueError("Train and validation indices overlap")
    pipe = make_pipeline()
    baseline = DummyClassifier(strategy="most_frequent")
    start = time.perf_counter()
    with warnings.catch_warnings(record=True) as caught:
        warnings.simplefilter("always")
        pipe.fit(texts[train], y[train])
        baseline.fit(np.zeros((len(train), 1)), y[train])
    warning_log = [{"category": w.category.__name__, "message": str(w.message)} for w in caught]
    if any(issubclass(w.category, ConvergenceWarning) for w in caught):
        raise RuntimeError("Convergence warning; no auto-tuning: " + json.dumps(warning_log))
    classes = pipe.classes_
    class_weights = compute_class_weight(class_weight="balanced", classes=classes, y=y[train])
    proba = pipe.predict_proba(texts[valid])
    if not np.isfinite(proba).all() or not np.allclose(proba.sum(axis=1), 1):
        raise ValueError("Invalid probabilities")
    return pipe, {
        "prediction": pipe.predict(texts[valid]),
        "probability": proba,
        "baseline_prediction": baseline.predict(np.zeros((len(valid), 1))),
        "classes": classes,
        "class_weights_train": dict(zip(classes, class_weights)),
        "warnings": warning_log,
        "elapsed_seconds": time.perf_counter() - start,
        "n_iter": pipe.named_steps["classifier"].n_iter_.tolist(),
        "vocabulary_size": len(pipe.named_steps["tfidf"].vocabulary_),
    }


def split_audit(rows, groups, assignments):
    audit = {"records": len(rows), "groups": len(set(groups)), "overlap": {}, "folds": {}}
    for key in ("split_group", "incident_id", "variant_id", "scenario_family", "workload"):
        buckets = defaultdict(set)
        for i, r in enumerate(rows):
            value = groups[i] if key == "split_group" else r[key]
            if value is not None:
                buckets[str(value)].add(int(assignments[i]))
        count = sum(len(v) > 1 for v in buckets.values())
        audit["overlap"][key] = count
        if key in ("split_group", "incident_id", "variant_id") and count:
            raise ValueError(f"{key} crosses folds")
    for fold in sorted(set(assignments)):
        ix = [i for i, value in enumerate(assignments) if value == fold]
        audit["folds"][str(fold)] = {"records": len(ix), "groups": len({groups[i] for i in ix}),
                                    "labels": dict(Counter(rows[i]["label"] for i in ix))}
    features = [token_bigrams(r["text"]) for r in rows]
    pairs, checked = [], 0
    for i in range(len(rows)):
        for j in range(i + 1, len(rows)):
            if assignments[i] == assignments[j]:
                continue
            checked += 1
            common = len(features[i] & features[j])
            union = len(features[i]) + len(features[j]) - common
            if union and 10 * common > 9 * union:
                pairs.append({"line_a": i + 1, "line_b": j + 1,
                              "source_a": rows[i]["source_id"], "source_b": rows[j]["source_id"],
                              "fold_a": int(assignments[i]), "fold_b": int(assignments[j]),
                              "jaccard": common / union})
    audit["similarity"] = {"method": "casefolded word-bigram set Jaccard strictly >0.90",
                            "cross_fold_pairs_checked": checked, "flagged_pairs": len(pairs),
                            "records_in_flagged_pairs": len({p[k] for p in pairs for k in ("source_a", "source_b")})}
    return audit, pairs


def write_summary(out, result, audit):
    lr, dummy = result["pooled_oof"]["logistic_regression"], result["pooled_oof"]["majority"]
    lines = ["# Báo cáo baseline classifier — D-008", "",
             "Đã chạy thí nghiệm thăm dò; không có test độc lập. Kết quả dưới đây là validation ngoài fold (OOF).", "",
             f"- Dữ liệu: {audit['records']} mẫu, {audit['groups']} nhóm, 15 lớp; StratifiedGroupKFold 5 fold, shuffle=True, seed=0, groups=split_group.",
             "- Input: text; collapse whitespace rồi lowercase trong TF-IDF. Giữ nguyên metadata null, tên tài nguyên và text sau sửa lỗi theo phương án 1.",
             "- TF-IDF word (1,2), min_df=1; Logistic Regression L2/C=1 tương đương alpha=1, lbfgs, balanced, max_iter=1000. Không tuning.",
             "- Vocabulary, IDF và class weights chỉ học trên train từng fold; không dùng metadata làm feature.", "",
             "| Mô hình | OOF Macro-F1 | OOF Accuracy | Số mẫu |", "|---|---:|---:|---:|",
             f"| TF-IDF + Logistic Regression | {lr['macro_f1']:.6f} | {lr['accuracy']:.6f} | {lr['samples']} |",
             f"| Majority baseline | {dummy['macro_f1']:.6f} | {dummy['accuracy']:.6f} | {dummy['samples']} |", "",
             "| Fold | Train | Validation | LR Macro-F1 | LR Accuracy | Majority Macro-F1 |", "|---|---:|---:|---:|---:|---:|"]
    for f in result["folds"]:
        lines.append(f"| {f['fold']} | {f['train_samples']} | {f['valid_samples']} | {f['logistic_regression']['macro_f1']:.6f} | {f['logistic_regression']['accuracy']:.6f} | {f['majority']['macro_f1']:.6f} |")
    lines += ["", "## Kết quả từng lớp — pooled OOF", "",
              "| Nhãn | Precision | Recall | F1 | Support |", "|---|---:|---:|---:|---:|"]
    for label in LABELS:
        r = lr["classification_report"][label]
        lines.append(f"| {label} | {r['precision']:.6f} | {r['recall']:.6f} | {r['f1-score']:.6f} | {int(r['support'])} |")
    lines += ["", "## Kiểm chứng và giới hạn", "",
              "- Mỗi mẫu có đúng một dự đoán OOF; mọi train/validation fold có đủ 15 lớp. Không overlap split_group, incident_id hoặc variant_id khác null.",
              f"- Có **{audit['similarity']['flagged_pairs']} cặp gần trùng >90% giữa fold mới**, liên quan {audit['similarity']['records_in_flagged_pairs']} mẫu. Lần xóa trước chỉ xử lý khác fold cũ; chia lại có thể tách các mẫu từng cùng fold. Xem near_duplicate_pairs.csv. Không tự xóa/gộp thêm.",
              "- Post-fix text và dữ liệu mô phỏng vẫn được giữ theo lựa chọn của người dùng. Điểm này không chứng minh khả năng chẩn đoán trước sửa lỗi, trên log thật độc lập hay unseen workload/family.",
              "- Nullable scenario_family/workload được chấp nhận trong schema riêng D-008; generic schema không bị nới lỏng. Không điền metadata thiếu.",
              "- Confidence là xác suất model chưa calibration; không có threshold abstention hay tiêu chí đạt production.",
              "- Final model refit toàn bộ development với cấu hình cố định; không có điểm đánh giá độc lập cho model refit. Đã kiểm tra save/load label và probability trên toàn bộ input.",
              "- Mean/std fold (ddof=0) nằm trong metrics.json; không diễn giải std là khoảng tin cậy thống kê.", "",
              "## Artifact và tái lập", "",
              "- config.json: cấu hình hiệu lực, versions, dữ liệu/code hashes; split_manifest.csv: fold mới và fold gốc.",
              "- data_audit.json, near_duplicate_pairs.csv: kiểm tra nhóm, độ phủ lớp và rủi ro tương đồng.",
              "- metrics.json, per_class_metrics.csv, confusion_matrix_lr.csv, confusion_matrix_majority.csv: kết quả thật.",
              "- oof_predictions.csv, oof_probabilities.csv: dự đoán từ fold model chưa thấy mẫu tương ứng khi fit.",
              f"- Model exploratory: {result['final_refit']['artifact']}; metadata và hashes được lưu cạnh model.",
              "- run.log, verification.json: tiến độ, warnings, kiểm tra bất biến dữ liệu và save/load.",
              "- Chạy từ classifier: `python -B -m src.train --output-dir results/<new-run> --model-dir models/<new-run>`; thư mục output phải chưa tồn tại. Chỉ load joblib do mình tạo và tin cậy.", "",
              "Bước tiếp cần người dùng quyết định: xử lý text sau sửa lỗi/provenance và quan hệ gần trùng trước khi diễn giải khả năng tổng quát; không tự chọn model/config khác từ điểm CV."]
    (out / "summary.md").write_text("\n".join(lines) + "\n", encoding="utf-8")


def run(dataset, manifest, output_dir, model_dir):
    out, model_dir = Path(output_dir), Path(model_dir)
    if out.exists() or model_dir.exists():
        raise FileExistsError("Use new output and model directories; existing runs are never overwritten")
    out.mkdir(parents=True)
    start = time.perf_counter()
    input_paths = {"dataset": Path(dataset), "original_manifest": Path(manifest)}
    input_hashes = {k: sha256(p) for k, p in input_paths.items()}

    def log(message):
        stamp = datetime.now(timezone.utc).isoformat()
        text = f"{stamp} {message}"
        with (out / "run.log").open("a", encoding="utf-8") as f:
            f.write(text + "\n")
        print(text, flush=True)

    try:
        log("Starting fixed D-008 exploratory run")
        rows, groups, original_folds = load_inputs(dataset, manifest)
        texts = np.array([r["text"] for r in rows], dtype=object)
        y = np.array([r["label"] for r in rows])
        splits, assignments = build_folds(y, groups)
        source_paths = [Path(__file__), Path(__file__).with_name("preprocessing.py"),
                        Path(__file__).with_name("configuration.py"), Path(__file__).with_name("data_foundation.py"),
                        Path(__file__).with_name("leakage_audit.py")]
        config = {
            "decision": "D-008", "started_utc": datetime.now(timezone.utc).isoformat(),
            "data_contract": "0.3-exploratory-D008", "ml_specification": "0.2-exploratory-D008",
            "command": sys.argv, "inputs": {k: str(p.resolve()) for k, p in input_paths.items()},
            "input_sha256": input_hashes, "source_sha256": {p.name: sha256(p) for p in source_paths},
            "versions": {"python": platform.python_version(), "numpy": np.__version__, "scipy": scipy.__version__,
                         "scikit-learn": sklearn.__version__, "joblib": joblib.__version__},
            "split": {"method": "StratifiedGroupKFold", "n_splits": 5, "shuffle": True, "random_state": 0,
                      "groups": "split_group", "original_fold_assignments_reused": False},
            "labels": LABELS, "zero_division": 0, "regularization": "alpha=1.0, l1_ratio=0.0 equivalent to C=1/L2 in sklearn 1.10",
            "pipeline_parameters": {name: step.get_params(deep=False) for name, step in make_pipeline().steps},
            "baseline_parameters": DummyClassifier(strategy="most_frequent").get_params(),
            "threads": 1, "hyperparameter_search": False, "independent_test": False,
        }
        write_json(out / "config.json", config)
        write_csv(out / "split_manifest.csv", ["dataset_line", "source_id", "split_group", "original_fold", "fold", "label"], [
            dict(dataset_line=i + 1, source_id=r["source_id"], split_group=groups[i],
                 original_fold=original_folds[i], fold=int(assignments[i]), label=r["label"])
            for i, r in enumerate(rows)
        ])
        audit, near_pairs = split_audit(rows, groups, assignments)
        audit["null_counts"] = {k: sum(r[k] is None for r in rows) for k in ("variant_id", "scenario_family", "workload")}
        audit["accepted_schema_issues"] = []
        write_json(out / "data_audit.json", audit)
        write_csv(out / "near_duplicate_pairs.csv", ["line_a", "line_b", "source_a", "source_b", "fold_a", "fold_b", "jaccard"], near_pairs)
        log(f"Split verified: {len(rows)} records, {len(set(groups))} groups; {len(near_pairs)} cross-fold near-duplicate pairs")
        prediction = np.empty(len(rows), dtype=object)
        dummy_prediction = np.empty(len(rows), dtype=object)
        probability = np.full((len(rows), len(LABELS)), np.nan)
        coverage = np.zeros(len(rows), dtype=int)
        fold_results = []
        with threadpool_limits(limits=1):
            for fold, (train, valid) in enumerate(splits, 1):
                pipe, info = fit_fold(texts, y, train, valid)
                if list(info["classes"]) != LABELS:
                    raise ValueError("Probability class ordering differs from fixed labels")
                prediction[valid] = info.pop("prediction")
                dummy_prediction[valid] = info.pop("baseline_prediction")
                probability[valid] = info.pop("probability")
                coverage[valid] += 1
                info.pop("classes")
                info.update(fold=fold, train_samples=len(train), valid_samples=len(valid),
                            train_groups=len(set(groups[train])), valid_groups=len(set(groups[valid])),
                            logistic_regression=metrics(y[valid], prediction[valid], LABELS),
                            majority=metrics(y[valid], dummy_prediction[valid], LABELS))
                fold_results.append(info)
                write_json(out / "fold_metrics.partial.json", fold_results)
                log(f"Fold {fold}: macro-F1={info['logistic_regression']['macro_f1']:.6f}, accuracy={info['logistic_regression']['accuracy']:.6f}, n_iter={info['n_iter']}, warnings={len(info['warnings'])}")
            if not np.all(coverage == 1) or not np.isfinite(probability).all():
                raise ValueError("Invalid OOF coverage/probabilities")
            pooled = {"logistic_regression": metrics(y, prediction, LABELS), "majority": metrics(y, dummy_prediction, LABELS)}
            result = {"evaluation": "development out-of-fold, not independent test", "labels": LABELS,
                      "folds": fold_results, "pooled_oof": pooled, "fold_mean_std": {}}
            for model in pooled:
                result["fold_mean_std"][model] = {
                    key: {"mean": float(np.mean([f[model][key] for f in fold_results])),
                          "std_ddof0": float(np.std([f[model][key] for f in fold_results]))}
                    for key in ("macro_f1", "accuracy")
                }
            write_csv(out / "oof_predictions.csv", ["source_id", "fold", "true_label", "predicted_label", "confidence", "majority_label"], [
                dict(source_id=r["source_id"], fold=int(assignments[i]), true_label=y[i], predicted_label=prediction[i],
                     confidence=float(probability[i].max()), majority_label=dummy_prediction[i]) for i, r in enumerate(rows)
            ])
            write_csv(out / "oof_probabilities.csv", ["source_id", *LABELS], [
                {"source_id": r["source_id"], **dict(zip(LABELS, probability[i]))} for i, r in enumerate(rows)
            ])
            per_class = []
            for model, values in pooled.items():
                for label in LABELS:
                    per_class.append({"model": model, "label": label, **values["classification_report"][label]})
                suffix = "lr" if model == "logistic_regression" else "majority"
                write_csv(out / f"confusion_matrix_{suffix}.csv", ["true_label", *LABELS], [
                    {"true_label": label, **dict(zip(LABELS, values["confusion_matrix"][i]))} for i, label in enumerate(LABELS)
                ])
            write_csv(out / "per_class_metrics.csv", ["model", "label", "precision", "recall", "f1-score", "support"], per_class)
            write_json(out / "metrics.json", result)
            log("OOF evaluation complete; refitting fixed model on all development records")
            final = make_pipeline()
            final_start = time.perf_counter()
            with warnings.catch_warnings(record=True) as caught:
                warnings.simplefilter("always")
                final.fit(texts, y)
            final_warnings = [{"category": w.category.__name__, "message": str(w.message)} for w in caught]
            if any(issubclass(w.category, ConvergenceWarning) for w in caught):
                raise RuntimeError("Final refit did not converge; no model published: " + json.dumps(final_warnings))
            model_dir.mkdir(parents=True)
            artifact = model_dir / "classifier.joblib"
            joblib.dump(final, artifact)
            loaded = joblib.load(artifact)  # Only the artifact generated in this run.
            if not np.array_equal(final.predict(texts), loaded.predict(texts)):
                raise ValueError("Saved model label mismatch")
            np.testing.assert_allclose(final.predict_proba(texts), loaded.predict_proba(texts), rtol=0, atol=1e-12)
            result["final_refit"] = {"artifact": str(artifact.resolve()), "sha256": sha256(artifact),
                                     "records": len(rows), "n_iter": final.named_steps["classifier"].n_iter_.tolist(),
                                     "vocabulary_size": len(final.named_steps["tfidf"].vocabulary_),
                                     "elapsed_seconds": time.perf_counter() - final_start, "warnings": final_warnings,
                                     "independent_evaluation": False}
        unchanged = all(sha256(p) == input_hashes[k] for k, p in input_paths.items())
        if not unchanged:
            raise ValueError("Input changed during run; results must not be used")
        verification = {"raw_dataset_and_manifest_unchanged": unchanged, "oof_coverage_once": bool(np.all(coverage == 1)),
                        "group_incident_variant_overlap_zero": True, "all_folds_cover_all_classes": True,
                        "probabilities_finite_and_sum_to_one": bool(np.isfinite(probability).all() and np.allclose(probability.sum(axis=1), 1)),
                        "save_load_labels_equal_all_records": True, "save_load_probabilities_atol": 1e-12,
                        "warnings": [w for f in fold_results for w in f["warnings"]] + final_warnings,
                        "elapsed_seconds": time.perf_counter() - start,
                        "new_manifest_sha256": sha256(out / "split_manifest.csv")}
        write_json(out / "verification.json", verification)
        write_json(out / "metrics.json", result)
        write_json(model_dir / "metadata.json", {"decision": "D-008", "purpose": "exploratory only", "config": config,
                   "final_refit": result["final_refit"], "result_directory": str(out.resolve()),
                   "new_manifest_sha256": verification["new_manifest_sha256"],
                   "limitations": "No independent test; post-fix text and cross-fold near-duplicates retained; uncalibrated confidence."})
        write_summary(out, result, audit)
        write_json(out / "run_status.json", {"status": "completed", "finished_utc": datetime.now(timezone.utc).isoformat()})
        log(f"Completed: OOF macro-F1={pooled['logistic_regression']['macro_f1']:.6f}, accuracy={pooled['logistic_regression']['accuracy']:.6f}; model save/load verified")
    except BaseException as exc:
        write_json(out / "run_status.json", {"status": "failed", "error": str(exc), "traceback": traceback.format_exc()})
        log(f"FAILED: {type(exc).__name__}: {exc}")
        raise


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--dataset", type=Path, default=Path("data/raw/dataset.jsonl"))
    parser.add_argument("--manifest", type=Path, default=Path("data/raw/split.csv"))
    parser.add_argument("--output-dir", type=Path, required=True)
    parser.add_argument("--model-dir", type=Path, required=True)
    args = parser.parse_args()
    run(args.dataset, args.manifest, args.output_dir, args.model_dir)


if __name__ == "__main__":
    main()
