"""User-authorized pre-split leakage screening; no automatic data repair or split."""

from __future__ import annotations

import argparse
from collections import Counter, defaultdict
import hashlib
import heapq
import json
from pathlib import Path
import platform
import re

from src.configuration import DatasetConfig, load_configured_dataset


def duplicate_summary(rows, normalize):
    buckets = defaultdict(list)
    for index, row in enumerate(rows, 1):
        buckets[normalize(row['text'])].append(index)
    clusters = []
    for indices in buckets.values():
        if len(indices) < 2:
            continue
        incident_count = len({rows[i - 1]['incident_id'] for i in indices})
        clusters.append({
            'records': indices, 'distinct_incidents': incident_count,
            'cross_incident': incident_count > 1,
            'label_conflict': len({rows[i - 1]['label'] for i in indices}) > 1,
        })
    cross = [group for group in clusters if group['cross_incident']]
    return {
        'duplicate_clusters': len(clusters),
        'records_in_duplicate_clusters': sum(len(g['records']) for g in clusters),
        'cross_incident_clusters': len(cross),
        'records_in_cross_incident_clusters': sum(len(g['records']) for g in cross),
        'conflicting_label_clusters': sum(g['label_conflict'] for g in clusters),
        'clusters': clusters,
    }


def token_bigrams(text):
    """Diagnostic only: casefold, Unicode word tokens, adjacent token pairs."""
    tokens = re.findall(r'\w+', text.casefold())
    if len(tokens) < 2:
        return {(token,) for token in tokens}
    return set(zip(tokens, tokens[1:]))


def screen(rows, top_n=20):
    if top_n < 1:
        raise ValueError('top_n must be positive')
    features = [token_bigrams(row['text']) for row in rows]
    best = []
    histogram = Counter()
    checked = 0
    for i, left in enumerate(rows):
        for j in range(i + 1, len(rows)):
            right = rows[j]
            if left['incident_id'] == right['incident_id']:
                continue
            checked += 1
            common = len(features[i] & features[j])
            union = len(features[i]) + len(features[j]) - common
            score = common / union if union else 0.0
            histogram[min(int(score * 10), 9)] += 1
            # Exact matches have their own complete report; ranking is for other pairs.
            if left['text'] != right['text']:
                item = (score, i, j)
                if len(best) < top_n:
                    heapq.heappush(best, item)
                elif item > best[0]:
                    heapq.heapreplace(best, item)
    ranked = []
    for score, i, j in sorted(best, reverse=True):
        a, b = rows[i], rows[j]
        ranked.append({
            'records': [i + 1, j + 1], 'jaccard_token_bigrams': round(score, 6),
            'same_label': a['label'] == b['label'],
            'same_family': a['scenario_family'] == b['scenario_family'],
            'same_non_null_family_variant': a['variant_id'] is not None and
                (a['scenario_family'], a['variant_id']) == (b['scenario_family'], b['variant_id']),
            'whitespace_equal': ' '.join(a['text'].split()) == ' '.join(b['text'].split()),
            'character_lengths': [len(a['text']), len(b['text'])],
        })
    marker_pattern = re.compile(
        r'^\s*(?:root[ _-]?cause|ground[ _-]?truth|expected[ _-]?label|'
        r'answer|solution|remediation|resolution|diagnosis)\s*[:=]', re.I | re.M)
    own_label = []
    markers = []
    metadata_mentions = {key: [] for key in ('incident_id', 'scenario_family', 'variant_id')}
    for n, row in enumerate(rows, 1):
        text = row['text']
        if re.search(r'(?<!\w)' + re.escape(row['label']) + r'(?!\w)', text, re.I):
            own_label.append(n)
        if marker_pattern.search(text):
            markers.append(n)
        for field in metadata_mentions:
            value = row[field]
            if value and re.search(r'(?<!\w)' + re.escape(value) + r'(?!\w)', text, re.I):
                metadata_mentions[field].append(n)
    return {
        'record_count': len(rows), 'distinct_incidents': len({r['incident_id'] for r in rows}),
        'exact_text': duplicate_summary(rows, lambda text: text),
        'whitespace_text': duplicate_summary(rows, lambda text: ' '.join(text.split())),
        'similarity': {
            'method': 'Jaccard of casefolded Unicode word-token bigram sets; no learned vocabulary or threshold.',
            'cross_incident_pairs_checked': checked,
            'score_histogram': {f'{i/10:.1f}-{(i+1)/10:.1f}': histogram[i] for i in range(10)},
            'histogram_intervals': 'Left inclusive, right exclusive except final bin includes 1.0.',
            'top_n_display_only': top_n, 'top_nonidentical_pairs': ranked,
        },
        'text_flags': {
            'own_label_literal_records': own_label,
            'answer_heading_records': markers,
            'metadata_literal_records': metadata_mentions,
            'interpretation': 'Review signals only; natural diagnostic terms and resource names may be legitimate. Not a secret scan.',
        },
        'limitations': [
            'No split exists: these are potential cross-fold risks, not observed train/validation overlap.',
            'No label accuracy, provenance, secret clearance or absence of leakage is certified.',
            'Similarity can reflect Kubernetes boilerplate; paraphrases and identifier changes can be missed.',
            'No automatic deletion, merging, preprocessing policy, similarity threshold or group decision.',
            'Text screening covers the current entire dataset by explicit user request; record this exposure when defining final evaluation.',
        ],
    }


def audit_file(path, top_n=20):
    path = Path(path)
    before = path.read_bytes()
    rows = load_configured_dataset(DatasetConfig(path=path))
    report = screen(rows, top_n)
    if before != path.read_bytes():
        raise RuntimeError('Dataset changed during audit')
    report['provenance'] = {
        'dataset_file': path.name, 'sha256': hashlib.sha256(before).hexdigest(),
        'bytes': len(before), 'python': platform.python_version(), 'raw_unchanged': True,
        'record_numbers': '1-based non-empty JSONL records, matching physical lines for this file if no blank lines.',
    }
    report['provenance']['blank_lines'] = sum(not line.strip() for line in before.decode('utf-8-sig').splitlines())
    return report


def render_markdown(report):
    lines = ['# Leakage screening before split', '',
             f"Records: {report['record_count']}; distinct incidents: {report['distinct_incidents']}.", '',
             '| Check | Duplicate clusters | Cross-incident clusters | Records in cross-incident clusters | Label-conflict clusters |',
             '|---|---:|---:|---:|---:|']
    for key in ('exact_text', 'whitespace_text'):
        item = report[key]
        lines.append(f"| {key} | {item['duplicate_clusters']} | {item['cross_incident_clusters']} | "
                     f"{item['records_in_cross_incident_clusters']} | {item['conflicting_label_clusters']} |")
    flags = report['text_flags']
    lines += ['', f"Literal own-label flags: {len(flags['own_label_literal_records'])} records.",
              f"Answer-heading flags: {len(flags['answer_heading_records'])} records.",
              '', 'These flags require review; counts alone do not establish answer leakage.',
              '', '## Highest-ranked nonidentical cross-incident pairs', '',
              report['similarity']['method'], '',
              f"Cross-incident pairs checked: {report['similarity']['cross_incident_pairs_checked']}.", '',
              '| Record numbers | Score | Same label | Same family | Same non-null family/variant |',
              '|---|---:|---|---|---|']
    for item in report['similarity']['top_nonidentical_pairs']:
        lines.append(f"| {item['records']} | {item['jaccard_token_bigrams']} | {item['same_label']} | "
                     f"{item['same_family']} | {item['same_non_null_family_variant']} |")
    lines += ['', 'Scores are ranking aids, not an approved near-duplicate threshold. No raw text or labels are copied into this report.',
              '', '## Cross-incident similarity histogram', '',
              '| Score interval | Pairs |', '|---|---:|']
    lines += [f'| {interval} | {count} |' for interval, count in report['similarity']['score_histogram'].items()]
    lines += ['', report['similarity']['histogram_intervals'],
              '', '## Limitations', ''] + ['- ' + item for item in report['limitations']]
    lines += ['', '## Provenance', '', '```json', json.dumps(report['provenance'], indent=2), '```', '']
    return '\n'.join(lines)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--dataset', required=True, type=Path)
    parser.add_argument('--output-dir', required=True, type=Path)
    parser.add_argument('--top-n', type=int, default=20)
    args = parser.parse_args()
    report = audit_file(args.dataset, args.top_n)
    args.output_dir.mkdir(parents=True, exist_ok=False)
    (args.output_dir / 'leakage_summary.json').write_text(json.dumps(report, indent=2), encoding='utf-8')
    (args.output_dir / 'summary.md').write_text(render_markdown(report), encoding='utf-8')
    print(f"Leakage screening saved: {report['record_count']} records; raw unchanged.")


if __name__ == '__main__':
    main()
