"""Lossless JSONL-to-JSON intake; not a labeled training dataset.

No text inspection, predictions, split assignment or model fitting.
"""
import argparse
import hashlib
import json
from pathlib import Path


def prepare(source, output_dir):
    source, output_dir = Path(source), Path(output_dir)
    if output_dir.exists():
        raise FileExistsError("Use a new output directory")
    original = source.read_bytes()
    rows = [json.loads(line) for line in original.decode("utf-8-sig").splitlines() if line.strip()]
    expected = {"text", "label", "incident_id", "scenario_family", "variant_id", "workload", "source_id"}
    if not rows or any(not isinstance(row, dict) or set(row) != expected for row in rows):
        raise ValueError("Unexpected source schema")
    ids = [row["source_id"] for row in rows]
    if any(not isinstance(value, str) or not value.strip() for value in ids) or len(set(ids)) != len(ids):
        raise ValueError("Source IDs must be nonempty and unique")
    output_dir.mkdir(parents=True)
    target = output_dir / "router_source_candidates.json"
    target.write_text(json.dumps(rows, ensure_ascii=False, indent=2, allow_nan=False) + "\n", encoding="utf-8")
    if json.loads(target.read_text(encoding="utf-8")) != rows or source.read_bytes() != original:
        raise RuntimeError("Source/copy verification failed")
    report = {
        "status": "source_candidates_only_not_labeled_not_training_ready",
        "source": str(source.resolve()), "source_sha256": hashlib.sha256(original).hexdigest(),
        "output": target.name, "output_sha256": hashlib.sha256(target.read_bytes()).hexdigest(),
        "records": len(rows), "source_fields": sorted(expected),
        "null_counts": {key: sum(row[key] is None for row in rows) for key in sorted(expected)},
        "missing_family_source_ids": [row["source_id"] for row in rows if row["scenario_family"] is None],
        "records_missing_family_or_workload": sum(row["scenario_family"] is None or row["workload"] is None for row in rows),
        "verification": {"all_records_preserved_in_source_order": True, "source_bytes_unchanged": True,
                         "all_original_values_preserved": True, "no_labels_or_metadata_invented": True},
        "pending": ["Approve grouping and classifier OOF/held-out preparation", "Freeze split before classifier features",
                    "Generate features, weak labels and separate quarantine", "Verify two-class support without changing threshold"],
    }
    (output_dir / "intake_manifest.json").write_text(json.dumps(report, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    return report


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--source", type=Path, required=True)
    parser.add_argument("--output-dir", type=Path, required=True)
    args = parser.parse_args()
    print(json.dumps(prepare(args.source, args.output_dir), indent=2))
