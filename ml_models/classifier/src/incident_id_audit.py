"""Check observed ID conventions, not externally verified incident identity."""

import argparse
from collections import Counter, defaultdict
import hashlib
import json
from pathlib import Path
import re

from src.configuration import DatasetConfig, load_configured_dataset


def review_ids(rows):
    sources = defaultdict(list)
    incidents = defaultdict(list)
    variants = defaultdict(list)
    violations = []
    identity_flags = []
    for n, row in enumerate(rows, 1):
        source = row['source_id']
        prefix = source.split(':', 1)[0]
        sources[prefix].append(n)
        incidents[row['incident_id']].append(n)
        if row['variant_id'] is not None:
            variants[(row['scenario_family'], row['variant_id'])].append(n)
        checks = {}
        if prefix == 'synthetic':
            expected = f"synthetic:{row['label'].lower()}:{row['scenario_family']}"
            checks = {
                'incident_matches_label_and_family': row['incident_id'] == expected,
                'variant_matches_source': row['variant_id'] == source,
                'variant_is_incident_config_child': bool(row['variant_id'] and
                    re.fullmatch(re.escape(row['incident_id']) + r':config-\d{2}', row['variant_id'])),
            }
            # IDs may retain old label words. Identity is checked against source,
            # not forced to match a current label or a variant's label component.
            if source.rsplit(':', 1)[0] != row['incident_id']:
                identity_flags.append({'record': n, 'check': 'incident_differs_from_source_parent'})
            if row['incident_id'].rsplit(':', 1)[-1] != row['scenario_family']:
                identity_flags.append({'record': n, 'check': 'incident_family_differs'})
            variant = row['variant_id']
            if variant is None or variant.rsplit(':', 2)[-2:] != source.rsplit(':', 2)[-2:]:
                identity_flags.append({'record': n, 'check': 'variant_family_or_config_differs_from_source'})
        elif prefix == 'so':
            checks = {'incident_matches_source': row['incident_id'] == 'incident:' + source}
        elif prefix == 'cloud-opsbench':
            checks = {
                'incident_matches_source_path': row['incident_id'] == 'incident:' + source.split(':', 1)[1],
                'non_null_variant_matches_family_namespace': row['variant_id'] is None or
                    bool(re.fullmatch(re.escape('cloud-opsbench:' + row['scenario_family'] + ':cfg-') +
                                      r'[0-9a-f]+', row['variant_id'])),
            }
        for check, passed in checks.items():
            if not passed:
                violations.append({'record': n, 'namespace': prefix, 'check': check})
                if prefix != 'synthetic':
                    identity_flags.append({'record': n, 'check': check})
    coherent = []
    synthetic_config_gaps = []
    for indices in incidents.values():
        members = [rows[n - 1] for n in indices]
        for field in ('label', 'scenario_family'):
            if len({r[field] for r in members}) > 1:
                coherent.append({'records': indices, 'field_with_multiple_values': field})
        if all(r['source_id'].startswith('synthetic:') for r in members):
            suffixes = [r['variant_id'].rsplit(':', 1)[-1] if r['variant_id'] else None for r in members]
            if Counter(suffixes) != Counter(f'config-{i:02d}' for i in range(1, 11)):
                synthetic_config_gaps.append({'records': indices})
    summary = {}
    for namespace, indices in sources.items():
        members = [rows[n - 1] for n in indices]
        counts = Counter(r['incident_id'] for r in members)
        summary[namespace] = {
            'records': len(members), 'incidents': len(counts),
            'incident_size_histogram': dict(sorted(Counter(counts.values()).items())),
            'null_variants': sum(r['variant_id'] is None for r in members),
        }
    shared_variants = []
    for indices in variants.values():
        members = [rows[n - 1] for n in indices]
        if len({r['incident_id'] for r in members}) > 1:
            shared_variants.append({
                'records': indices,
                'distinct_incidents': len({r['incident_id'] for r in members}),
                'distinct_labels': len({r['label'] for r in members}),
                'distinct_workloads': len({r['workload'] for r in members}),
                'source_namespaces': sorted({r['source_id'].split(':', 1)[0] for r in members}),
            })
    return {
        'record_count': len(rows), 'incident_count': len(incidents),
        'source_namespace_summary': summary,
        'unknown_source_namespace_records': sum(len(indices) for key, indices in sources.items()
                                               if key not in {'so', 'cloud-opsbench', 'synthetic'}),
        'observed_convention_violations': violations,
        'source_identity_inconsistencies': identity_flags,
        'convention_interpretation': 'Name/label differences are informational; a stable ID need not change after a label change. Use source_identity_inconsistencies and coherence flags for review, never auto-rewrite.',
        'incident_coherence_flags': coherent,
        'synthetic_config_01_to_10_deviations': synthetic_config_gaps,
        'duplicate_source_id_count': len(rows) - len({r['source_id'] for r in rows}),
        'family_variant_spanning_incidents': shared_variants,
        'rules_status': 'Observed conventions for this dataset, not an approved schema or proof of provenance.',
        'rules': {
            'synthetic': 'incident = source parent before :config-NN; family and config suffix agree with variant. Most name components match label; exceptions are recorded, not identity errors. Observed groups have configs 01..10 once each.',
            'so': 'incident = incident:<source_id>.',
            'cloud-opsbench': 'incident = incident:<source path>; non-null variant = cloud-opsbench:<family>:cfg-<hex>.',
        },
        'limitations': [
            'Source namespaces are strings in the supplied file; original sources and generator were not independently verified.',
            'Shared variant or similar text does not establish that two source records are the same incident.',
            'No incident ID is rewritten by this checker; a flagged convention mismatch requires evidence review.',
            'Grouping by incident preserves the 10 synthetic variants but does not necessarily enforce config-disjoint evaluation on other namespaces.',
        ],
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--dataset', required=True, type=Path)
    parser.add_argument('--output-dir', required=True, type=Path)
    args = parser.parse_args()
    before = args.dataset.read_bytes()
    report = review_ids(load_configured_dataset(DatasetConfig(path=args.dataset)))
    if args.dataset.read_bytes() != before:
        raise RuntimeError('Dataset changed during review')
    report['provenance'] = {'dataset_file': args.dataset.name,
                            'sha256': hashlib.sha256(before).hexdigest(),
                            'raw_unchanged': True, 'incident_ids_changed': 0}
    args.output_dir.mkdir(parents=True, exist_ok=False)
    (args.output_dir / 'incident_id_summary.json').write_text(json.dumps(report, indent=2), encoding='utf-8')
    print(f"Reviewed {report['record_count']} records: "
          f"{len(report['source_identity_inconsistencies'])} source-identity flags; no IDs changed.")


if __name__ == '__main__':
    main()
