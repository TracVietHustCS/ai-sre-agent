"""Dataset-independent classifier data configuration.

The schema below mirrors DATA_CONTRACT v0.2-draft. Its status is kept explicit:
it is available for review and software tests, not represented as an approved
research decision. No dataset path is selected until real data is supplied.
"""

from dataclasses import dataclass
from pathlib import Path

from src.data_foundation import Schema, load_jsonl, validate_records


DATA_CONTRACT_VERSION = "0.2-draft"
DATA_CONTRACT_STATUS = "Proposed"

PROPOSED_DATASET_SCHEMA = Schema(
    fields={
        "text": str,
        "label": str,
        "incident_id": str,
        "scenario_family": str,
        "variant_id": str,
        "workload": str,
        "source_id": str,
    },
    non_empty=frozenset(
        {"text", "label", "incident_id", "scenario_family", "variant_id", "workload", "source_id"}
    ),
    nullable=frozenset({"variant_id"}),  # Approved exception: D-004.
)


@dataclass(frozen=True)
class DatasetConfig:
    """Runtime inputs for loading and auditing a dataset."""

    path: Path | None = None
    encoding: str = "utf-8-sig"
    text_field: str = "text"
    label_field: str = "label"
    schema: Schema = PROPOSED_DATASET_SCHEMA


DEFAULT_DATASET_CONFIG = DatasetConfig()


class DatasetSchemaError(ValueError):
    """Loaded records failed the configured schema."""

    def __init__(self, issues: list[str]):
        self.issues = issues
        super().__init__("\n".join(issues))


def load_configured_dataset(config: DatasetConfig = DEFAULT_DATASET_CONFIG) -> list[dict]:
    """Load and validate the configured JSONL dataset without altering it."""
    if config.path is None:
        raise ValueError("DatasetConfig.path must be set before loading a dataset")
    records = load_jsonl(config.path, encoding=config.encoding)
    issues = validate_records(records, config.schema)
    if issues:
        raise DatasetSchemaError(issues)
    return records
