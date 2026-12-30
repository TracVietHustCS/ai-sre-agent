"""Offline V5/Router smoke test using the scenario failure-signal summaries.

These summaries are shorter than live pod describe/events/log snapshots, so label
agreement is diagnostic only and is not a model accuracy estimate.
"""
from __future__ import annotations

import argparse
import csv
import os
from pathlib import Path
import sys

import yaml

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "agent-backend"))
from app.infra.ml import predict_incident  # noqa: E402


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--scenarios", type=Path, default=ROOT / "scenarios")
    parser.add_argument("--output", type=Path, default=ROOT / "eval" / "results" / "v5_scenarios_offline.csv")
    parser.add_argument("--mode", choices=("rule", "ml"), default="rule")
    args = parser.parse_args()
    os.environ["ML_ROUTER_MODE"] = args.mode
    rows = []
    for path in sorted(args.scenarios.glob("*/expected.yaml")):
        expected = yaml.safe_load(path.read_text(encoding="utf-8"))
        signals = expected.get("expected_failure_signals") or []
        text = (f"Name: {expected['target_deployment']}\nNamespace: demo\n"
                "Events:\n  Type Reason Message\n"
                + "\n".join(f"  Warning {signal} {signal}" for signal in signals))
        result = predict_incident(text)
        rows.append({"scenario_id": expected["id"], "expected_category": expected["category"],
                     "classifier_label": result.get("classifier_label", ""),
                     "classifier_confidence": result.get("classifier_confidence", ""),
                     "label_match": result.get("classifier_label") == expected["category"],
                     "router_tier": result["model_tier"], "routing_method": result["routing_method"],
                     "error": result.get("error", "")})
    args.output.parent.mkdir(parents=True, exist_ok=True)
    with args.output.open("w", encoding="utf-8", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=list(rows[0]))
        writer.writeheader()
        writer.writerows(rows)
    failures = sum(row["routing_method"] == "fallback" for row in rows)
    matches = sum(row["label_match"] for row in rows)
    print(f"{len(rows)} scenario summaries; {matches} label matches; {failures} inference fallbacks")
    print(f"Report: {args.output}")
    if failures:
        raise SystemExit(1)


if __name__ == "__main__":
    main()
