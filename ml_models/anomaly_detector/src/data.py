"""Explicit reader for the supplied flat JSON detector dataset.

This module validates and separates the observed row schema only. It does not
choose splits, interpret labels, transform features, or fit a model.
"""
import json
from dataclasses import dataclass
from pathlib import Path

import numpy as np


TIMESTAMP_FIELD = 'timestamp'
LABEL_FIELD = 'label'
FEATURE_FIELDS = (
    'cpu_usage_cores',
    'memory_working_set_mb',
    'memory_failure_rate',
    'network_receive_bps',
    'network_transmit_bps',
    'network_receive_error_rate',
    'network_transmit_error_rate',
    'network_receive_drop_rate',
    'network_transmit_drop_rate',
    'disk_io_rate',
    'disk_write_rate',
    'req_rate',
    'response_time_sum_rate',
)
LABEL_VALUES = frozenset({'NORMAL', 'ANOMALY'})
EXPECTED_FIELDS = frozenset((TIMESTAMP_FIELD, LABEL_FIELD, *FEATURE_FIELDS))


@dataclass(frozen=True)
class Dataset:
    timestamps: np.ndarray
    features: np.ndarray
    feature_names: tuple
    labels: tuple


def load_json(path):
    """Read the user-supplied JSON array and keep metadata outside X."""
    with Path(path).open('r', encoding='utf-8') as stream:
        rows = json.load(stream)
    if not isinstance(rows, list) or not rows:
        raise ValueError('Expected a nonempty JSON array of row objects')

    timestamps, labels, values = [], [], []
    for index, row in enumerate(rows):
        if not isinstance(row, dict) or set(row) != EXPECTED_FIELDS:
            raise ValueError(f'Row {index} does not match the observed dataset schema')
        timestamp = row[TIMESTAMP_FIELD]
        label = row[LABEL_FIELD]
        if isinstance(timestamp, bool) or not isinstance(timestamp, int):
            raise ValueError(f'Row {index} timestamp must be an integer epoch value')
        if label not in LABEL_VALUES:
            raise ValueError(f'Row {index} label is not a recognized dataset label')
        row_values = []
        for name in FEATURE_FIELDS:
            value = row[name]
            if isinstance(value, bool) or not isinstance(value, (int, float)):
                raise ValueError(f'Row {index} feature {name} must be numeric')
            row_values.append(float(value))
        timestamps.append(timestamp)
        labels.append(label)
        values.append(row_values)

    x = np.asarray(values, dtype=float)
    if not np.isfinite(x).all():
        raise ValueError('Dataset contains nonfinite feature values')
    return Dataset(np.asarray(timestamps, dtype=np.int64), x, FEATURE_FIELDS, tuple(labels))
