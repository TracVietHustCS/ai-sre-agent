"""Software fixtures only; never used as research data or metrics."""
import csv
import json
import tempfile
import unittest
from pathlib import Path

import joblib
import numpy as np
from threadpoolctl import threadpool_limits

from src.configuration import PROPOSED_DATASET_SCHEMA
from src.data_foundation import validate_records
from src.preprocessing import normalize_texts
from src.train import EXPERIMENT_SCHEMA, LABELS, build_folds, fit_fold, load_inputs, metrics


class TrainingTests(unittest.TestCase):
    def test_normalization_preserves_diagnostics_and_rejects_invalid_input(self):
        raw = "\tOOMKilled 137\nFailedScheduling  not found forbidden  pod-ab123\n"
        expected = "OOMKilled 137 FailedScheduling not found forbidden pod-ab123"
        self.assertEqual(normalize_texts([raw]), [expected])
        self.assertEqual(normalize_texts(normalize_texts([raw])), [expected])
        for invalid in ["bare string", [None], ["  "], [False]]:
            with self.subTest(invalid=invalid), self.assertRaises(ValueError):
                normalize_texts(invalid)

    def test_scoped_null_policy_does_not_relax_generic_schema_or_input_fields(self):
        row = {k: "fixture" for k in PROPOSED_DATASET_SCHEMA.fields}
        row.update(scenario_family=None, workload=None, variant_id=None)
        self.assertEqual(validate_records([row], EXPERIMENT_SCHEMA), [])
        self.assertEqual(len(validate_records([row], PROPOSED_DATASET_SCHEMA)), 2)
        for field in ("text", "label", "source_id", "incident_id"):
            self.assertTrue(validate_records([dict(row, **{field: None})], EXPERIMENT_SCHEMA))

    def test_folds_are_deterministic_group_disjoint_and_cover_each_record_once(self):
        y = np.array(["A", "B"] * 6)
        groups = np.repeat([f"g{i}" for i in range(6)], 2)
        splits, assignments = build_folds(y, groups, n_splits=3)
        self.assertTrue(np.array_equal(assignments, build_folds(y, groups, n_splits=3)[1]))
        counts = np.zeros(len(y), dtype=int)
        for tr, va in splits:
            self.assertFalse(set(groups[tr]) & set(groups[va]))
            self.assertFalse(set(tr) & set(va))
            self.assertEqual(set(y[va]), {"A", "B"})
            counts[va] += 1
        np.testing.assert_array_equal(counts, np.ones(len(y)))
        with self.assertRaises(ValueError):
            build_folds(y, np.repeat("one-group", len(y)), n_splits=3)

    def test_vocabulary_idf_and_class_weights_learn_from_train_only(self):
        text = np.array(["base alpha alpha", "base alpha second", "base alpha third", "base beta only", "validationonly base beta"])
        y = np.array(["A", "A", "A", "B", "B"])
        with threadpool_limits(limits=1):
            pipe, info = fit_fold(text, y, np.arange(4), np.array([4]))
        vectorizer = pipe.named_steps["tfidf"]
        self.assertNotIn("validationonly", vectorizer.vocabulary_)
        alpha_idf = vectorizer.idf_[vectorizer.vocabulary_["alpha"]]
        self.assertAlmostEqual(alpha_idf, np.log(5 / 4) + 1)
        self.assertAlmostEqual(info["class_weights_train"]["A"], 4 / 6)
        self.assertAlmostEqual(info["class_weights_train"]["B"], 2.0)
        self.assertEqual(info["baseline_prediction"].tolist(), ["A"])
        before = dict(vectorizer.vocabulary_)
        pipe.predict(["anotherneverobserved validationonly"])
        self.assertEqual(vectorizer.vocabulary_, before)
        with self.assertRaises(ValueError):
            fit_fold(text, y, np.arange(4), np.array([3]))
        with tempfile.TemporaryDirectory() as d:
            path = Path(d) / "fixture.joblib"
            joblib.dump(pipe, path)
            loaded = joblib.load(path)
            np.testing.assert_array_equal(pipe.predict(text), loaded.predict(text))
            np.testing.assert_allclose(pipe.predict_proba(text), loaded.predict_proba(text), rtol=0, atol=1e-12)

    def test_metrics_include_fixed_class_set_and_known_confusion(self):
        m = metrics(["A", "A", "B", "B"], ["A", "B", "B", "B"], ["A", "B", "C"])
        self.assertEqual(m["confusion_matrix"], [[1, 1, 0], [0, 2, 0], [0, 0, 0]])
        self.assertAlmostEqual(m["accuracy"], .75)
        self.assertAlmostEqual(m["macro_f1"], (2 / 3 + .8) / 3)
        self.assertEqual(m["classification_report"]["C"]["support"], 0)

    def test_manifest_join_by_identity_not_order_and_duplicate_rejected(self):
        rows = [dict(text="fixture observation", label=label, source_id=f"s{i}",
                     incident_id=f"i{i}", variant_id=None, scenario_family=None, workload=None)
                for i, label in enumerate(LABELS)]
        entries = [dict(source_id=f"s{i}", split_group=f"g{i}", fold="1") for i in reversed(range(len(rows)))]
        with tempfile.TemporaryDirectory() as d:
            dataset, manifest = Path(d) / "data.jsonl", Path(d) / "split.csv"
            dataset.write_text("".join(json.dumps(r) + "\n" for r in rows), encoding="utf-8")

            def write_manifest(values):
                with manifest.open("w", encoding="utf-8", newline="") as f:
                    writer = csv.DictWriter(f, fieldnames=["source_id", "split_group", "fold"])
                    writer.writeheader()
                    writer.writerows(values)

            write_manifest(entries)
            actual, groups, _ = load_inputs(dataset, manifest)
            self.assertEqual(actual, rows)
            self.assertEqual(groups.tolist(), [f"g{i}" for i in range(len(rows))])
            write_manifest(entries + [entries[0]])
            with self.assertRaisesRegex(ValueError, "1:1"):
                load_inputs(dataset, manifest)


if __name__ == "__main__":
    unittest.main()
