import json
import tempfile
import unittest
from pathlib import Path

from src.data_foundation import (
    DatasetFormatError,
    Schema,
    audit_records,
    load_jsonl,
    prepare_eda,
    validate_records,
)
from src.configuration import (
    DATA_CONTRACT_STATUS,
    DATA_CONTRACT_VERSION,
    DEFAULT_DATASET_CONFIG,
    DatasetConfig,
    DatasetSchemaError,
    PROPOSED_DATASET_SCHEMA,
    load_configured_dataset,
)


class DataFoundationTests(unittest.TestCase):
    def test_configuration_declares_proposed_contract_without_dataset_path(self):
        self.assertEqual(DATA_CONTRACT_VERSION, "0.2-draft")
        self.assertEqual(DATA_CONTRACT_STATUS, "Proposed")
        self.assertIsNone(DEFAULT_DATASET_CONFIG.path)
        self.assertEqual(DEFAULT_DATASET_CONFIG.schema, PROPOSED_DATASET_SCHEMA)
        self.assertEqual(
            set(PROPOSED_DATASET_SCHEMA.fields),
            {"text", "label", "incident_id", "scenario_family", "variant_id", "workload", "source_id"},
        )

    def test_configured_loader_applies_encoding_and_schema(self):
        record = {
            "text": "sample observation",
            "label": "DRAFT_LABEL",
            "incident_id": "fixture-1",
            "scenario_family": "fixture-family",
            "variant_id": "fixture-v1",
            "workload": "fixture-app",
            "source_id": "synthetic-test-only",
        }
        with tempfile.TemporaryDirectory() as temp:
            path = Path(temp) / "fixture.jsonl"
            path.write_text(json.dumps(record) + "\n", encoding="utf-8")
            config = DatasetConfig(path=path)
            self.assertEqual(load_configured_dataset(config), [record])

            invalid = dict(record)
            invalid["text"] = "  "
            path.write_text(json.dumps(invalid) + "\n", encoding="utf-8")
            with self.assertRaises(DatasetSchemaError):
                load_configured_dataset(config)

    def test_configured_loader_requires_dataset_path(self):
        with self.assertRaisesRegex(ValueError, "path must be set"):
            load_configured_dataset(DEFAULT_DATASET_CONFIG)

    def test_configured_loader_allows_null_variant_but_preserves_constraints(self):
        record = {field: "fixture" for field in PROPOSED_DATASET_SCHEMA.fields}
        with tempfile.TemporaryDirectory() as temp:
            path = Path(temp) / "fixture.jsonl"
            config = DatasetConfig(path=path)
            for value in (None, "fixture-v1"):
                with self.subTest(accepted_variant=value):
                    row = dict(record, variant_id=value)
                    path.write_text(json.dumps(row) + "\n", encoding="utf-8")
                    self.assertEqual(load_configured_dataset(config), [row])
            for value in ("", "  ", 1, False, [], {}):
                with self.subTest(rejected_variant=value):
                    path.write_text(json.dumps(dict(record, variant_id=value)), encoding="utf-8")
                    with self.assertRaises(DatasetSchemaError):
                        load_configured_dataset(config)
            missing = dict(record)
            del missing["variant_id"]
            path.write_text(json.dumps(missing), encoding="utf-8")
            with self.assertRaisesRegex(DatasetSchemaError, "missing required field 'variant_id'"):
                load_configured_dataset(config)
            for field in record.keys() - {"variant_id"}:
                with self.subTest(non_nullable_field=field):
                    row = dict(record)
                    row[field] = None
                    path.write_text(json.dumps(row), encoding="utf-8")
                    with self.assertRaisesRegex(DatasetSchemaError, f"'{field}' is null"):
                        load_configured_dataset(config)

    def test_load_jsonl_preserves_records_and_escaped_newlines(self):
        rows = [{"body": "line one\nline two", "group": "g1"}]
        with tempfile.TemporaryDirectory() as temp:
            path = Path(temp) / "fixture.jsonl"
            path.write_text(json.dumps(rows[0]) + "\n", encoding="utf-8")
            self.assertEqual(load_jsonl(path), rows)

    def test_load_reports_bad_line_and_non_object(self):
        with tempfile.TemporaryDirectory() as temp:
            path = Path(temp) / "bad.jsonl"
            path.write_text('{"x": 1}\n[]\n{bad}\n', encoding="utf-8")
            with self.assertRaises(DatasetFormatError) as caught:
                load_jsonl(path)
        self.assertEqual(len(caught.exception.issues), 2)
        self.assertIn("line 2", str(caught.exception))
        self.assertIn("line 3", str(caught.exception))

    def test_schema_is_caller_supplied_and_collects_issues(self):
        schema = Schema({"body": str, "count": int}, frozenset({"body"}))
        issues = validate_records(
            [{"body": "  ", "count": True}, {"body": None}], schema
        )
        self.assertEqual(len(issues), 4)
        self.assertTrue(any("empty" in issue for issue in issues))
        self.assertTrue(any("expected int" in issue for issue in issues))
        self.assertTrue(any("missing required" in issue for issue in issues))

    def test_audit_is_descriptive_and_counts_duplicates_and_missing(self):
        rows = [
            {"body": "abc", "kind": "A"},
            {"body": "abc", "kind": "A"},
            {"body": None, "kind": "B"},
            {"body": "  ", "kind": None},
        ]
        before = [dict(row) for row in rows]
        report = prepare_eda(rows, text_field="body", label_field="kind")
        self.assertEqual(report["record_count"], 4)
        self.assertEqual(report["exact_duplicate_records"], 1)
        self.assertEqual(report["text"]["missing_or_non_string"], 1)
        self.assertEqual(report["text"]["empty_or_whitespace"], 1)
        self.assertEqual(report["text"]["exact_duplicate_texts"], 1)
        self.assertEqual(report["label_counts"], {"A": 2, "B": 1})
        self.assertEqual(rows, before)


if __name__ == "__main__":
    unittest.main()
