"""Pre-split metadata inventory only; no text/label EDA or split selection."""

from __future__ import annotations

import argparse
import hashlib
import json
import platform
from collections import Counter, defaultdict
from pathlib import Path
from statistics import median

from src.configuration import DATA_CONTRACT_VERSION, DatasetConfig, load_configured_dataset


FIELDS = ('incident_id', 'scenario_family', 'variant_id', 'workload', 'source_id')


def group_summary(rows, keys):
    """Exclude incomplete keys rather than merging unrelated null groups."""
    counts = Counter(tuple(row[k] for k in keys) for row in rows
                     if all(row.get(k) is not None for k in keys))
    sizes = list(counts.values())
    return {
        'keys': list(keys), 'complete_records': sum(sizes),
        'incomplete_records': len(rows) - sum(sizes), 'groups': len(sizes),
        'singleton_groups': sum(n == 1 for n in sizes),
        'size_min': min(sizes, default=0),
        'size_median': median(sizes) if sizes else None,
        'size_max': max(sizes, default=0),
        'group_size_histogram': dict(sorted(Counter(sizes).items())),
    }


def relation_summary(rows, keys, target):
    """Multiple targets are review signals, not automatically metadata errors."""
    mapping = defaultdict(set)
    for row in rows:
        if all(row.get(k) is not None for k in (*keys, target)):
            mapping[tuple(row[k] for k in keys)].add(row[target])
    return {
        'keys': list(keys), 'target': target, 'groups_checked': len(mapping),
        'groups_with_multiple_targets': sum(len(v) > 1 for v in mapping.values()),
        'max_distinct_targets': max(map(len, mapping.values()), default=0),
    }


def summarize_metadata(rows):
    # Select metadata explicitly: text and label never reach the analysis helpers.
    metadata = [{key: row.get(key) for key in FIELDS} for row in rows]
    return {
        'record_count': len(metadata),
        'fields': {
            field: {
                'null_count': sum(row[field] is None for row in metadata),
                'distinct_non_null': len({row[field] for row in metadata if row[field] is not None}),
                'null_record_numbers': [i for i, row in enumerate(metadata, 1) if row[field] is None],
            } for field in FIELDS
        },
        'candidate_group_summaries': [group_summary(metadata, keys) for keys in (
            ('incident_id',), ('source_id', 'incident_id'),
            ('scenario_family',), ('scenario_family', 'variant_id'),
            ('source_id', 'scenario_family', 'variant_id'), ('workload',), ('source_id',),
        )],
        'relationships': [relation_summary(metadata, keys, target) for keys, target in (
            (('incident_id',), 'source_id'),
            (('incident_id',), 'scenario_family'),
            (('incident_id',), 'variant_id'),
            (('incident_id',), 'workload'),
            (('source_id', 'incident_id'), 'scenario_family'),
            (('variant_id',), 'scenario_family'),
            (('scenario_family', 'variant_id'), 'incident_id'),
            (('scenario_family', 'variant_id'), 'source_id'),
        )],
    }


def audit_file(path):
    path = Path(path)
    before = path.read_bytes()
    rows = load_configured_dataset(DatasetConfig(path=path))
    report = summarize_metadata(rows)
    if before != path.read_bytes():
        raise RuntimeError('Dataset changed during audit; discard results and retry')
    report['provenance'] = {
        'dataset_file': path.name, 'bytes': len(before),
        'sha256': hashlib.sha256(before).hexdigest(),
        'python': platform.python_version(), 'schema': DATA_CONTRACT_VERSION,
        'schema_status': 'Proposed except D-004', 'schema_passed': True,
        'raw_unchanged': True,
    }
    report['scope'] = 'Pre-split metadata only; no text/label analysis, split, or training.'
    return report


def render_markdown(report):
    lines = ['# Pre-split metadata audit', '', report['scope'], '',
             f"Records: {report['record_count']}; schema validation passed.", '',
             '| Field | Distinct non-null | Null |', '|---|---:|---:|']
    for field, stats in report['fields'].items():
        lines.append(f"| {field} | {stats['distinct_non_null']} | {stats['null_count']} |")
    lines += ['', '## Candidate grouping inventory — not approved split policies', '',
              '| Key | Groups | Incomplete rows | Min / median / max size | Singleton groups |',
              '|---|---:|---:|---|---:|']
    for item in report['candidate_group_summaries']:
        lines.append(f"| {' + '.join(item['keys'])} | {item['groups']} | {item['incomplete_records']} | "
                     f"{item['size_min']} / {item['size_median']} / {item['size_max']} | {item['singleton_groups']} |")
    lines += ['', '## Relationships requiring interpretation', '',
              '| Key → target | Groups checked | Multiple targets | Maximum targets |', '|---|---:|---:|---:|']
    for item in report['relationships']:
        lines.append(f"| {' + '.join(item['keys'])} → {item['target']} | {item['groups_checked']} | "
                     f"{item['groups_with_multiple_targets']} | {item['max_distinct_targets']} |")
    lines += ['', '## Limits and next approval gate', '',
              '- Multiple targets do not by themselves prove incorrect metadata or leakage.',
              '- Missing variant IDs are excluded from candidate variant counts; no IDs were imputed.',
              '- Group count alone cannot establish feasible K or class coverage; neither K nor a test ratio is selected.',
              '- Confirm provenance and ID semantics, then approve group policy and a locked test manifest.',
              '- After approval: development-only label coverage, text lengths, duplicates/conflicts, leakage review and plots.',
              '- No labels or text were inspected for design selection. No split files or model were created.',
              '', '## Reproducibility', '', '```json',
              json.dumps(report['provenance'], indent=2), '```', '']
    return '\n'.join(lines)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--dataset', required=True, type=Path)
    parser.add_argument('--output-dir', required=True, type=Path)
    args = parser.parse_args()
    report = audit_file(args.dataset)
    args.output_dir.mkdir(parents=True, exist_ok=False)
    (args.output_dir / 'metadata_summary.json').write_text(json.dumps(report, indent=2), encoding='utf-8')
    (args.output_dir / 'summary.md').write_text(render_markdown(report), encoding='utf-8')
    print(f"Metadata audit saved: {report['record_count']} records; schema passed.")


if __name__ == '__main__':
    main()
