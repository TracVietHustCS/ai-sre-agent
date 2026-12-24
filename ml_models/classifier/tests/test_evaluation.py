import json
import tempfile
import unittest
from pathlib import Path

import numpy as np

from src.configuration import DatasetSchemaError, PROPOSED_DATASET_SCHEMA
from src.evaluate import load_test, score_model


class FrozenModel:
    classes_ = np.array(["A", "B"])

    def predict(self, texts):
        assert texts == ["first observation", "second observation"]
        return np.array(["A", "A"])

    def predict_proba(self, texts):
        return np.array([[0.8, 0.2], [0.6, 0.4]])


class EvaluationTests(unittest.TestCase):
    def test_null_workload_scope_and_input_rejection(self):
        row = dict(text="observation", label="A", incident_id="i", scenario_family="f",
                   variant_id=None, workload=None, source_id="s")
        with tempfile.TemporaryDirectory() as folder:
            p = Path(folder) / "test.jsonl"
            p.write_text(json.dumps(row), encoding="utf-8")
            self.assertIsNone(load_test(p)[0]["workload"])
            self.assertNotIn("workload", PROPOSED_DATASET_SCHEMA.nullable)
            for field in ("text", "scenario_family", "incident_id", "label", "source_id"):
                p.write_text(json.dumps(dict(row, **{field: None})), encoding="utf-8")
                with self.assertRaises(DatasetSchemaError):
                    load_test(p)
            p.write_text(json.dumps(row) + "\n" + json.dumps(row), encoding="utf-8")
            with self.assertRaisesRegex(ValueError, "unique"):
                load_test(p)

    def test_known_metrics_without_fit_or_metadata_features(self):
        rows = [dict(text=text, label=label, source_id=str(i), incident_id="i", workload=None)
                for i, (text, label) in enumerate(zip(
                    ["first observation", "second observation"], ["A", "B"]))]
        result, predictions, _ = score_model(FrozenModel(), rows)
        self.assertEqual(result["correct"], 1)
        self.assertEqual(result["accuracy"], 0.5)
        self.assertAlmostEqual(result["macro_f1"], 1 / 3)
        self.assertEqual(result["confusion_matrix"], [[1, 0], [1, 0]])
        self.assertEqual(predictions[1]["confidence"], 0.6)
        rows[1]["label"] = "UNKNOWN"
        with self.assertRaisesRegex(ValueError, "label set"):
            score_model(FrozenModel(), rows)
