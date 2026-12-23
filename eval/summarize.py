"""Aggregate raw.csv evaluation results into a Markdown ablation summary."""

from __future__ import annotations

import argparse
import csv
from collections import defaultdict
from pathlib import Path


def summarize_csvs(csv_paths: list[Path]) -> str:
    """Read one or more raw.csv files and return a Markdown summary table."""
    groups: dict[str, list[dict[str, str]]] = defaultdict(list)
    for path in csv_paths:
        with path.open("r", encoding="utf-8", newline="") as fh:
            for row in csv.DictReader(fh):
                groups[row.get("config", "default")].append(row)

    lines = [
        "# Eval Summary (Ablation)",
        "",
        "| Config | Cases | Fix Success (%) | Diagnosis Acc (%) | Avg Tool Calls | Avg Cost ($) | Avg Latency (s) |",
        "|---|---:|---:|---:|---:|---:|---:|",
    ]
    for cfg, rows in groups.items():
        n = len(rows)
        fix_pct = 100.0 * sum(float(r.get("fix_success", 0)) for r in rows) / n
        diag_pct = 100.0 * sum(float(r.get("diagnosis_correct", 0)) for r in rows) / n
        tools = sum(float(r.get("tool_calls", 0)) for r in rows) / n
        cost = sum(float(r.get("cost_usd", 0)) for r in rows) / n
        lat = sum(float(r.get("latency_s", 0)) for r in rows) / n
        lines.append(
            f"| {cfg} | {n} | {fix_pct:.1f}% | {diag_pct:.1f}% | {tools:.2f} | ${cost:.4f} | {lat:.1f}s |"
        )
    return "\n".join(lines) + "\n"


def main() -> None:
    parser = argparse.ArgumentParser(description="Summarize eval raw.csv files")
    parser.add_argument("csvs", nargs="+", type=Path)
    parser.add_argument("--output", type=Path, default=None)
    args = parser.parse_args()
    md = summarize_csvs(args.csvs)
    if args.output:
        args.output.write_text(md, encoding="utf-8")
        print(f"Wrote summary -> {args.output}")
    else:
        print(md)


if __name__ == "__main__":
    main()
