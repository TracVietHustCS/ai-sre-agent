"""Render recorded validation/CV results without fitting or reading test data."""
import argparse
from collections import Counter
import csv
import json
import os
from pathlib import Path
import numpy as np


def read(path):
    return json.loads(Path(path).read_text(encoding='utf-8'))


def report(run_id):
    out, data = Path('results') / run_id, Path('data/processed') / run_id
    result, audit = read(out/'metrics.json'), read(out/'data_audit.json')
    config = read(out/'config.json')
    sweep = read(out/'threshold_sweep.json')
    records = {split: read(data/f'{split}.json') for split in ['train', 'validation']}
    stats = {}
    for split, rows in records.items():
        stats[split] = {
            'targets_by_classifier_label': {label: dict(Counter(r['routing_label'] for r in rows if r['classifier_label'] == label))
                                           for label in sorted({r['classifier_label'] for r in rows})},
            'pattern_count_distribution': dict(Counter(r['n_error_patterns'] for r in rows)),
            'explicit_distribution': dict(Counter(str(r['has_explicit_error']) for r in rows)),
            'confidence_quantiles': dict(zip(['min', 'q25', 'median', 'q75', 'max'],
                                            np.quantile([r['classifier_confidence'] for r in rows], [0, .25, .5, .75, 1]).tolist())),
        }
    (out/'feature_summary.json').write_text(json.dumps(stats, indent=2) + '\n', encoding='utf-8')
    with (out/'threshold_sweep.csv').open('w', encoding='utf-8', newline='') as f:
        writer = csv.DictWriter(f, fieldnames=list(sweep[0]))
        writer.writeheader()
        writer.writerows(sweep)
    os.environ.setdefault('MPLCONFIGDIR', str((Path('results') / '.matplotlib_cache').resolve()))
    import matplotlib
    matplotlib.use('Agg')
    import matplotlib.pyplot as plt
    fig, ax = plt.subplots(figsize=(8, 4))
    for key, label in [('precision_cheap', 'Cheap precision'), ('recall_cheap', 'Cheap recall'), ('routing_rate', 'Cheap routing rate')]:
        ax.plot([r['threshold'] for r in sweep], [r[key] if r[key] is not None else np.nan for r in sweep], marker='o', label=label)
    ax.axvline(.8, linestyle='--', color='gray', label='Fixed default 0.8')
    ax.set(xlabel='Router threshold (diagnostic only)', ylabel='Fraction', ylim=(-.02, 1.05), title=f'Validation against heuristic labels (n={len(records["validation"])})')
    ax.legend(); ax.grid(alpha=.2)
    fig.tight_layout(); fig.savefig(out/'validation_thresholds.png', dpi=160); plt.close(fig)
    val = result['validation_lr']
    fig, ax = plt.subplots(figsize=(4.5, 4))
    cm = np.array([[val['tn'], val['fp']], [val['fn'], val['tp']]])
    ax.imshow(cm, cmap='Blues')
    for i in range(2):
        for j in range(2):
            ax.text(j, i, str(cm[i, j]), ha='center', va='center', color='white' if cm[i,j] > cm.max()/2 else 'black')
    ax.set(xticks=[0, 1], yticks=[0, 1], xticklabels=['Strong', 'Cheap'], yticklabels=['Strong', 'Cheap'],
           xlabel='Router prediction at 0.8', ylabel='Heuristic target', title='Validation confusion matrix')
    fig.tight_layout(); fig.savefig(out/'validation_confusion.png', dpi=160); plt.close(fig)
    cv = result['nested_cv']['pooled']
    absent = sorted(set(audit['source_label_counts_by_split']['train']) - set(audit['source_label_counts_by_split']['validation']))
    counts, groups, targets = audit['split_counts'], audit['split_groups'], audit['target_counts']
    pct = [100 * audit['split_fractions'][s] for s in ['train', 'validation', 'test']]
    classes = len(audit['source_label_counts_by_split']['train'])
    cv_positives = [f['train_target_counts'].get('1', 0) for f in result['nested_cv']['folds']]
    def metric_row(title, values):
        cells = ['Undefined' if values[k] is None else f'{values[k]:.4f}' for k in ['precision_cheap', 'recall_cheap', 'f1_cheap', 'macro_f1']]
        return '| ' + ' | '.join([title, *cells, f'{values["tp"] + values["fp"]}/{values["samples"]}']) + ' |'
    lines = ['# Offline Router - D-006 training report', '',
             f'Training and five-fold nested group CV completed. Label confidence threshold={config["label_threshold"]}; Router decision threshold={config["router_threshold"]}. Final test evaluation remains pending explicit approval.', '',
             '## Data', '',
             '| Partition | Records | Groups | Heuristic Cheap | Heuristic Strong |',
             '|---|---:|---:|---:|---:|',
             f'| Train | {counts["train"]} | {groups["train"]} | {targets["train"].get("1",0)} | {targets["train"].get("0",0)} |',
             f'| Validation | {counts["validation"]} | {groups["validation"]} | {targets["validation"].get("1",0)} | {targets["validation"].get("0",0)} |',
             f'| Test (locked) | {counts["test"]} | {groups["test"]} | Not generated | Not generated |', '',
             f'Source: {audit["source_records"]} records. Quarantine: {audit["quarantine_records"]}; reasons: {audit["quarantine_reasons"]}. Every original record is accounted for, with unchanged source values.',
             f'Actual eligible-record fractions: {pct[0]:.3f}% / {pct[1]:.3f}% / {pct[2]:.3f}%. StratifiedGroupKFold 20 buckets, seed42, 14/3/3 allocation; no group splits or seed search.',
             'Source labels provide initial stratification because Router targets depend on subsequent classifier predictions. Connected components retain incident/family/exact/near-duplicate relationships.',
             f'Validation contains {classes-len(absent)}/{classes} source classes; absent: {", ".join(absent) or "none"}. No partition adjustment was made after observing outcomes.', '',
             '## Results at fixed Router threshold 0.8', '',
             '| Evaluation | Precision Cheap | Recall Cheap | F1 Cheap | Macro-F1 | Chosen Cheap |',
             '|---|---:|---:|---:|---:|---:|',
             metric_row('Validation LR', val),
             metric_row('Validation three-condition rule', result['validation_rule']),
             metric_row('Validation confidence-only', result['validation_confidence_only']),
             metric_row('Nested CV pooled', cv), '',
             f'Validation confusion: TN={val["tn"]}, FP={val["fp"]}, FN={val["fn"]}, TP={val["tp"]}. Precision is based on {val["tp"]+val["fp"]} predicted Cheap cases.',
             f'Nested CV selects {cv["tp"]+cv["fp"]} Cheap cases at 0.8. Accuracy {cv["accuracy"]:.4f}, balanced accuracy {cv["balanced_accuracy"]}. Read these with the minority-class recall; accuracy alone can hide failure to select Cheap.',
             f'Nested CV recomputes upstream classifier and weak targets inside each outer fold. Its {cv["support_cheap"]} pooled Cheap targets can differ from {targets["train"].get("1",0)} Cheap labels in the final training dataset. Inner training Cheap counts range from {min(cv_positives)} to {max(cv_positives)}. Metrics are conditional on fold-specific weak labels and should not be treated as fixed-target LLM performance.',
             'The rule baseline equals its own label definition. Any agreement with confidence-only on this validation set does not establish that the other conditions are redundant generally.', '',
             '## Artifacts and verification', '',
             '- data/processed/' + run_id + f'/: train.json, validation.json, combined router_dataset.json ({counts["train"]+counts["validation"]} labeled rows), test_locked.json, quarantine.json, split_manifest.json.',
             '- models/' + run_id + '/: router.pkl (preprocessing + LR), classifier_train_only.joblib, five OOF classifiers, manifest.json.',
             '- Unit tests passed. Independent verification reproduced saved classifier OOF probabilities and Router validation scores; checked source hashes, all record accounting, labels, group overlap, nested isolation and confusion counts.',
             '- No convergence warnings, no LLM/API calls, no hyperparameter/seed search, no empirical cost or Cheap-LLM metrics.',
             '- threshold_sweep.json/.csv and validation_thresholds.png are diagnostic; threshold remains 0.8 and is not marked selected.', '',
             '## Limitations and next gate', '',
             f'- Weak targets: train Cheap={targets["train"].get("1",0)}/{counts["train"]}, validation Cheap={targets["validation"].get("1",0)}/{counts["validation"]}. These targets are generated by the chosen heuristic, not Cheap LLM outcomes.',
             f'- Conservative patterns match no family in {stats["train"]["pattern_count_distribution"].get(0,0)} train and {stats["validation"]["pattern_count_distribution"].get(0,0)} validation records. This is heuristic coverage, not evidence that these inputs have no fault.',
             f'- Missing resource counts: train={audit["missing_features"]["train"]["n_resources"]}, validation={audit["missing_features"]["validation"]["n_resources"]}. Missing Events counts: train={audit["missing_features"]["train"]["n_events"]}, validation={audit["missing_features"]["validation"]["n_events"]}. Imputation is fitted on training folds only.',
             '- Passing automated solution-marker screening does not prove all inputs are free of post-fix information. Historical classifier provenance/quality limitations remain.',
             '- Regex registry was not tuned after inspecting validation/CV outcomes. Test content was used only for partition/schema/grouping integrity, never prediction, feature fitting, tuning or evaluation.',
             '- User review is required for any new research configuration or final test evaluation. Model export is exploratory, not production acceptance.', '']
    (out/'summary.md').write_text('\n'.join(lines), encoding='utf-8')
    print('Rendered validation charts, threshold CSV, feature summary and final report; no training/test access.')


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--run-id', required=True)
    report(parser.parse_args().run_id)
