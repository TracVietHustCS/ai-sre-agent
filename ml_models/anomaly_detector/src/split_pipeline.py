"""Reproducible, provenance-aware RS-Anomic development split.

No estimator is fitted and no test labels or metrics are evaluated here.
"""
import csv
import hashlib
import json
from collections import Counter, defaultdict
from itertools import product
from pathlib import Path

import numpy as np
from sklearn.preprocessing import StandardScaler

from .data import load_json


PURGE_SECONDS = 90
TARGETS = (0.70, 0.15, 0.15)
SPLITS = ('train', 'validation', 'test')


def _sha(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def _manifest(path, dataset):
    with Path(path).open(newline='', encoding='utf-8-sig') as stream:
        reader = csv.DictReader(stream)
        required = {'sample_index', 'timestamp', 'label', 'run', 'scenario_family', 'split_group'}
        if set(reader.fieldnames or ()) != required:
            raise ValueError('Unexpected manifest columns')
        rows = list(reader)
    if len(rows) != len(dataset.labels):
        raise ValueError('Manifest row count differs from JSON')
    for i, row in enumerate(rows):
        if int(row['sample_index']) != i or int(row['timestamp']) != int(dataset.timestamps[i]) or row['label'] != dataset.labels[i]:
            raise ValueError(f'Manifest/JSON mismatch at row {i}')
        if not all(row[k] for k in ('run', 'scenario_family', 'split_group')):
            raise ValueError(f'Missing provenance at row {i}')
    return rows


def _normal_assign(rows):
    groups = defaultdict(list)
    for i, row in enumerate(rows):
        if row['label'] == 'NORMAL':
            groups[row['split_group']].append(i)
    if len(groups) < 3:
        raise ValueError('Need at least three normal time groups')
    ordered = sorted(groups, key=lambda g: (int(rows[groups[g][0]]['timestamp']), g))
    spans = [(min(int(rows[i]['timestamp']) for i in groups[g]),
              max(int(rows[i]['timestamp']) for i in groups[g])) for g in ordered]
    if any(spans[i][1] >= spans[i + 1][0] for i in range(len(spans) - 1)):
        raise ValueError('Normal split groups overlap in time')
    cumulative = np.cumsum([len(groups[g]) for g in ordered])
    total = int(cumulative[-1])
    best = min(((abs(int(cumulative[a - 1]) - .70 * total) +
                 abs(int(cumulative[b - 1]) - .85 * total), a, b)
                for a in range(1, len(ordered) - 1)
                for b in range(a + 1, len(ordered))), key=lambda x: (x[0], x[1], x[2]))
    _, a, b = best
    assignments = {}
    for split, group_set in zip(SPLITS, (ordered[:a], ordered[a:b], ordered[b:])):
        for group in group_set:
            assignments.update({i: split for i in groups[group]})
    purged = set()
    for left, right in ((a - 1, a), (b - 1, b)):
        left_max, right_min = spans[left][1], spans[right][0]
        # Keep a strict >= 90-second gap between retained observations.
        for i in groups[ordered[left]]:
            if int(rows[i]['timestamp']) > right_min - PURGE_SECONDS:
                purged.add(i)
        for i in groups[ordered[right]]:
            if int(rows[i]['timestamp']) < left_max + PURGE_SECONDS:
                purged.add(i)
    for i in purged:
        assignments[i] = 'purged'
    return assignments


def _anomaly_assign(rows):
    groups = defaultdict(list)
    for i, row in enumerate(rows):
        if row['label'] == 'ANOMALY':
            groups[row['split_group']].append(i)
    names = sorted(groups)
    if len(names) < 3:
        raise ValueError('Need at least three anomaly groups')
    total = sum(map(len, groups.values()))
    best = None
    for choices in product(range(3), repeat=len(names)):
        counts = [sum(len(groups[g]) for g, part in zip(names, choices) if part == j) for j in range(3)]
        if min(counts) == 0:
            continue
        objective = sum(abs(counts[j] - TARGETS[j] * total) for j in range(3))
        candidate = (objective, choices)
        if best is None or candidate < best:
            best = candidate
    if best is None:
        raise ValueError('No nonempty group split possible')
    return {i: SPLITS[part] for group, part in zip(names, best[1]) for i in groups[group]}


def make_split(json_path, manifest_path, report_path):
    dataset = load_json(json_path)
    rows = _manifest(manifest_path, dataset)
    report = json.loads(Path(report_path).read_text(encoding='utf-8'))
    names = tuple(report['recommended_initial_features'])
    if len(names) != 9 or len(set(names)) != 9 or any(n not in dataset.feature_names for n in names):
        raise ValueError('Report must provide nine unique dataset feature names')
    if set(names) & {'timestamp', 'label', *rows[0].keys()}:
        raise ValueError('Metadata/label selected as features')
    assignments = _normal_assign(rows)
    assignments.update(_anomaly_assign(rows))
    if len(assignments) != len(rows):
        raise ValueError('Unassigned dataset rows')
    normal_train = [i for i, (row, split) in enumerate(zip(rows, (assignments[j] for j in range(len(rows)))))
                    if row['label'] == 'NORMAL' and split == 'train']
    columns = [dataset.feature_names.index(n) for n in names]
    scaler = StandardScaler().fit(dataset.features[np.ix_(normal_train, columns)])
    stats = {}
    for split in (*SPLITS, 'purged'):
        indices = [i for i in range(len(rows)) if assignments[i] == split]
        subset = [rows[i] for i in indices]
        stats[split] = {'rows': len(indices), 'labels': dict(Counter(r['label'] for r in subset)),
                        'split_groups': dict(sorted(Counter(r['split_group'] for r in subset).items())),
                        'scenario_families': dict(sorted(Counter(r['scenario_family'] for r in subset).items()))}
    return rows, assignments, names, scaler, stats, {'json': _sha(json_path), 'manifest': _sha(manifest_path), 'report': _sha(report_path)}


def prepared_arrays(json_path, manifest_path, report_path):
    """Return ordered, train-scaled arrays; never refit on validation or test."""
    dataset = load_json(json_path)
    _, assignments, names, scaler, _, _ = make_split(json_path, manifest_path, report_path)
    columns = [dataset.feature_names.index(name) for name in names]
    prepared = {}
    for split in SPLITS:
        indices = np.asarray([i for i in range(len(dataset.labels)) if assignments[i] == split], dtype=np.int64)
        prepared[split] = {'sample_index': indices,
                           'features': scaler.transform(dataset.features[np.ix_(indices, columns)]),
                           'labels': tuple(dataset.labels[i] for i in indices)}
    return names, prepared


def export(json_path, manifest_path, report_path, output_dir):
    output = Path(output_dir)
    if output.exists():
        raise FileExistsError(output)
    rows, assignments, names, scaler, stats, hashes = make_split(json_path, manifest_path, report_path)
    output.mkdir(parents=True)
    with (output / 'split_manifest.csv').open('w', newline='', encoding='utf-8') as stream:
        writer = csv.writer(stream)
        writer.writerow(('sample_index', 'split', 'timestamp', 'label', 'run', 'scenario_family', 'split_group'))
        for i, row in enumerate(rows):
            writer.writerow((i, assignments[i], *(row[k] for k in ('timestamp', 'label', 'run', 'scenario_family', 'split_group'))))
    (output / 'summary.json').write_text(json.dumps({'targets': dict(zip(SPLITS, TARGETS)), 'purge_seconds': PURGE_SECONDS,
        'features': names, 'counts': stats, 'input_sha256': hashes, 'scaler_fit': 'train NORMAL only'}, indent=2) + '\n', encoding='utf-8')
    (output / 'scaler.json').write_text(json.dumps({'feature_names': names, 'mean': scaler.mean_.tolist(),
        'scale': scaler.scale_.tolist(), 'n_samples_seen': int(scaler.n_samples_seen_)}, indent=2) + '\n', encoding='utf-8')
    return stats
