"""Offline unit tests for injector/normalize.py, eval/judge.py, and eval/summarize.py."""

from __future__ import annotations

import csv
from pathlib import Path

from eval.judge import judge_diagnosis
from eval.summarize import summarize_csvs
from injector.normalize import normalize_text


def test_normalize_strips_pod_hashes_ips_timestamps_and_svc_names():
    raw = (
        "2026-12-22T04:10:24Z Pod svc-01-7d9c8f6b5-abcde on 10.244.0.15 "
        "containerd://abcdef1234567890abcdef1234567890 failed 3m12s ago"
    )
    norm = normalize_text(raw)
    assert "2026-12-22" not in norm
    assert "7d9c8f6b5" not in norm
    assert "abcde" not in norm
    assert "10.244.0.15" not in norm
    assert "abcdef1234567890" not in norm
    assert "3m12s" not in norm
    assert "<TS>" in norm
    assert "<POD>" in norm
    assert "<IP>" in norm
    assert "<CID>" in norm
    assert "<DUR>" in norm


def test_judge_offline_matches_agent_category_and_keywords():
    expected = {
        "category": "BAD_COMMAND_OR_ARGS",
        "agent_category": "OTHER",
        "root_cause_keywords": ["nonexistent-cmd", "command"],
    }
    resp_ok = {
        "message": "Chẩn đoán (OTHER): container failed because /bin/nonexistent-cmd was not found.",
        "steps": [],
    }
    ok, _ = judge_diagnosis(resp_ok, expected, no_judge=True)
    assert ok == 1

    resp_bad = {"message": "Pod is healthy.", "steps": []}
    bad, _ = judge_diagnosis(resp_bad, expected, no_judge=True)
    assert bad == 0


def test_router_prediction_does_not_count_as_correct_diagnosis():
    response = {"message": "Unable to diagnose", "steps": [
        {"node": "route", "title": "Route", "detail": "label=IMAGE_NOT_FOUND"}
    ]}
    correct, _ = judge_diagnosis(response, {"category": "IMAGE_NOT_FOUND"}, no_judge=True)
    assert correct == 0


def test_summarize_csvs_computes_averages(tmp_path: Path):
    csv_file = tmp_path / "raw.csv"
    with csv_file.open("w", encoding="utf-8", newline="") as fh:
        w = csv.DictWriter(
            fh,
            fieldnames=["config", "fix_success", "diagnosis_correct", "tool_calls", "cost_usd", "latency_s"],
        )
        w.writeheader()
        w.writerow({"config": "cheap", "fix_success": 1, "diagnosis_correct": 1, "tool_calls": 4, "cost_usd": 0.01, "latency_s": 10})
        w.writerow({"config": "cheap", "fix_success": 0, "diagnosis_correct": 1, "tool_calls": 6, "cost_usd": 0.03, "latency_s": 20})

    md = summarize_csvs([csv_file])
    assert "| cheap | 2 | 50.0% | 100.0% | 5.00 | $0.0200 | 15.0s |" in md
