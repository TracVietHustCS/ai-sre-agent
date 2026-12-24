"""Dataset-independent JSONL loading, schema checks, and descriptive audit helpers.

Schema details are supplied by the caller because the classifier data contract is
still Proposed. This module never repairs records or chooses research policies.
"""

from __future__ import annotations

import json
from collections import Counter
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Iterable, Mapping


@dataclass(frozen=True)
class Schema:
    fields: Mapping[str, type]
    non_empty: frozenset[str] = frozenset()
    nullable: frozenset[str] = frozenset()


class DatasetFormatError(ValueError):
    """JSONL input could not be parsed; line numbers are retained."""

    def __init__(self, issues: list[str]):
        self.issues = issues
        super().__init__("\n".join(issues))


def load_jsonl(path: str | Path, *, encoding: str = "utf-8-sig") -> list[dict[str, Any]]:
    """Load UTF-8 JSONL without dropping or modifying any record."""
    records: list[dict[str, Any]] = []
    issues: list[str] = []
    with Path(path).open("r", encoding=encoding) as stream:
        for line_number, raw in enumerate(stream, 1):
            if not raw.strip():
                continue
            try:
                item = json.loads(raw)
            except json.JSONDecodeError as exc:
                issues.append(f"line {line_number}: invalid JSON ({exc.msg})")
                continue
            if not isinstance(item, dict):
                issues.append(f"line {line_number}: expected a JSON object")
                continue
            records.append(item)
    if issues:
        raise DatasetFormatError(issues)
    return records


def validate_records(records: Iterable[Mapping[str, Any]], schema: Schema) -> list[str]:
    """Return all schema issues, preserving row order and never mutating input."""
    issues: list[str] = []
    for row_number, record in enumerate(records, 1):
        for field, expected in schema.fields.items():
            if field not in record:
                issues.append(f"record {row_number}: missing required field '{field}'")
                continue
            value = record[field]
            if value is None:
                if field not in schema.nullable:
                    issues.append(f"record {row_number}: '{field}' is null")
            elif not isinstance(value, expected) or (expected is int and isinstance(value, bool)):
                issues.append(f"record {row_number}: '{field}' expected {expected.__name__}")
            elif field in schema.non_empty and isinstance(value, str) and not value.strip():
                issues.append(f"record {row_number}: '{field}' is empty")
    return issues


def audit_records(
    records: Iterable[Mapping[str, Any]],
    *,
    text_field: str | None = None,
    label_field: str | None = None,
) -> dict[str, Any]:
    """Prepare non-destructive descriptive EDA statistics for supplied records."""
    rows = list(records)
    result: dict[str, Any] = {
        "record_count": len(rows),
        "field_presence": dict(sorted(Counter(k for row in rows for k in row).items())),
        "exact_duplicate_records": len(rows) - len({json.dumps(dict(r), sort_keys=True, ensure_ascii=False) for r in rows}),
    }
    if text_field is not None:
        values = [r.get(text_field) for r in rows]
        texts = [v for v in values if isinstance(v, str)]
        lengths = [len(v) for v in texts]
        result["text"] = {
            "field": text_field,
            "missing_or_non_string": len(rows) - len(texts),
            "empty_or_whitespace": sum(not value.strip() for value in texts),
            "character_count_min": min(lengths) if lengths else None,
            "character_count_max": max(lengths) if lengths else None,
            "character_count_mean": (sum(lengths) / len(lengths)) if lengths else None,
            "exact_duplicate_texts": len(texts) - len(set(texts)),
        }
    if label_field is not None:
        labels = [r.get(label_field) for r in rows]
        result["label_counts"] = dict(sorted(Counter(str(v) for v in labels if v is not None).items()))
    return result


def prepare_eda(records: Iterable[Mapping[str, Any]], *, text_field: str | None = None,
                label_field: str | None = None) -> dict[str, Any]:
    """Return a presentation-ready descriptive summary; does not inspect partitions."""
    return audit_records(records, text_field=text_field, label_field=label_field)
