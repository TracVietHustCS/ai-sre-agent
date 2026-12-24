"""Deterministic group construction and stratified 70/15/15 allocation."""
from collections import Counter
import re
import numpy as np
from sklearn.model_selection import StratifiedGroupKFold


def token_bigrams(text):
    tokens = re.findall(r'\w+', text.casefold())
    return set(zip(tokens, tokens[1:])) if len(tokens) >= 2 else {(t,) for t in tokens}


def connected_groups(rows):
    parent = list(range(len(rows)))

    def find(i):
        while parent[i] != i:
            parent[i] = parent[parent[i]]
            i = parent[i]
        return i

    def union(i, j):
        a, b = find(i), find(j)
        parent[max(a, b)] = min(a, b)

    # Globally ambiguous variant values are not sufficient identity. Incidents,
    # family, source_id and text similarity define the component instead.
    for key in ('incident_id', 'scenario_family', 'source_id'):
        seen = {}
        for i, row in enumerate(rows):
            value = row.get(key)
            if value is not None:
                if value in seen:
                    union(i, seen[value])
                else:
                    seen[value] = i
    exact, near = [], []
    normalized = [' '.join(r['text'].split()).casefold() for r in rows]
    bigrams = [token_bigrams(r['text']) for r in rows]
    for i in range(len(rows)):
        for j in range(i + 1, len(rows)):
            if normalized[i] == normalized[j]:
                union(i, j)
                exact.append([i, j])
            elif min(len(bigrams[i]), len(bigrams[j])) > .9 * max(len(bigrams[i]), len(bigrams[j])):
                common = len(bigrams[i] & bigrams[j])
                total = len(bigrams[i]) + len(bigrams[j]) - common
                if total and 10 * common > 9 * total:
                    union(i, j)
                    near.append([i, j, common / total])
    groups = [f'g{find(i):05d}' for i in range(len(rows))]
    return groups, {'exact_pairs': exact, 'near_pairs': near, 'group_sizes': dict(Counter(groups))}


def stratified_partition(rows, groups, seed=42):
    """20 SGKF buckets: 14 train, 3 validation, 3 test; no seed search.

    Groups are indivisible, so row percentages are approximate.
    """
    if len(set(groups)) < 20:
        raise ValueError('Fewer than 20 independent groups for the fixed stratified allocation')
    labels = np.array([r['label'] for r in rows])
    groups = np.array(groups)
    assignments = np.full(len(rows), '', dtype=object)
    buckets = np.full(len(rows), -1, dtype=int)
    splitter = StratifiedGroupKFold(n_splits=20, shuffle=True, random_state=seed)
    for fold, (_, valid) in enumerate(splitter.split(np.zeros(len(rows)), labels, groups)):
        assignments[valid] = 'train' if fold < 14 else 'validation' if fold < 17 else 'test'
        buckets[valid] = fold
    if any(v == '' for v in assignments):
        raise ValueError('Incomplete partition')
    for group in set(groups):
        if len(set(assignments[groups == group])) != 1:
            raise ValueError('Group crosses split')
    train_classes = set(labels[assignments == 'train'])
    if train_classes != set(labels):
        raise ValueError('Training partition does not cover every source class; no seed search')
    return assignments.tolist(), buckets.tolist()


def cv_folds(labels, groups, folds=5, seed=42):
    labels, groups = np.asarray(labels), np.asarray(groups)
    if len(set(groups)) < folds:
        raise ValueError('Insufficient groups for CV')
    splits = list(StratifiedGroupKFold(n_splits=folds, shuffle=True, random_state=seed).split(
        np.zeros(len(labels)), labels, groups))
    coverage = np.zeros(len(labels), dtype=int)
    for train, valid in splits:
        if set(groups[train]) & set(groups[valid]):
            raise ValueError('CV group leakage')
        if set(labels[train]) != set(labels):
            raise ValueError('CV training fold lacks a class; no automatic design change')
        coverage[valid] += 1
    if not np.all(coverage == 1):
        raise ValueError('Invalid OOF coverage')
    return splits
