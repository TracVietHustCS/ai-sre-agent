"""Normalize Kubernetes text (describe, events, logs) to prevent data leakage in Classifier training."""

from __future__ import annotations

import re

_PATTERNS: list[tuple[re.Pattern[str], str]] = [
    # ISO-8601 timestamps (e.g. 2026-12-22T04:10:24Z or 2026-12-22 04:10:24+07:00)
    (re.compile(r"\d{4}-\d{2}-\d{2}[T ]\d{2}:\d{2}:\d{2}(?:\.\d+)?(?:Z|[+-]\d{2}:?\d{2})?"), "<TS>"),
    # Relative Kubernetes durations in events/describe (e.g. 3m12s, 45s, 2h)
    (re.compile(r"\b\d+[smhd](?:\d+[smhd])*\b"), "<DUR>"),
    # IPv4 addresses
    (re.compile(r"\b\d{1,3}(?:\.\d{1,3}){3}\b"), "<IP>"),
    # Container IDs (containerd://..., docker://...)
    (re.compile(r"(?:containerd|docker)://[a-f0-9]{12,64}"), "<CID>"),
    # Pod names with ReplicaSet + pod hash (e.g. svc-01-7d9c8f6b5-abcde -> <POD>)
    (re.compile(r"\b[a-z0-9-]+-[a-f0-9]{8,10}-[a-z0-9]{5}\b"), "<POD>"),
    # ReplicaSet names (e.g. svc-01-7d9c8f6b5 -> <RS>)
    (re.compile(r"\b[a-z0-9-]+-[a-f0-9]{8,10}\b"), "<RS>"),
    # Neutral service/deployment names (svc-01, svc-02, ...)
    (re.compile(r"\bsvc-\d{2}\b"), "<SVC>"),
]


def normalize_text(text: str) -> str:
    """Strip pod hashes, IPs, timestamps, container IDs, and scenario names."""
    out = text
    for pattern, repl in _PATTERNS:
        out = pattern.sub(repl, out)
    return out
