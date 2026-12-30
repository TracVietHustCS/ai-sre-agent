#!/usr/bin/env python3
"""Xuất feature từ Prometheus ra CSV/JSON để train hoặc đánh giá detector.

Chạy từ thư mục ml_models/anomaly_detector:
    python -m src.export_metrics --minutes 60 --label NORMAL > data/normal.csv
    python -m src.export_metrics --minutes 10 --format json --label ANOMALY > data/anomaly.json
"""
from __future__ import annotations

import argparse
import json
import sys
import time

from .features import query_range, write_csv


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--prom", default="http://127.0.0.1:30090")
    ap.add_argument("--minutes", type=float, default=60)
    ap.add_argument("--step", type=int, default=60, help="giây giữa hai dòng")
    ap.add_argument("--format", choices=("csv", "json"), default="csv")
    ap.add_argument(
        "--label",
        choices=("NORMAL", "ANOMALY"),
        default="",
        help="ghi thêm cột label (NORMAL hoặc ANOMALY)",
    )
    a = ap.parse_args()
    end = time.time()
    rows = query_range(a.prom, end - 60 * a.minutes, end, a.step)
    if a.label:
        for r in rows:
            r["label"] = a.label
    if a.format == "json":
        json.dump(rows, sys.stdout, ensure_ascii=False, allow_nan=False, indent=2)
        print()
    else:
        write_csv(rows, sys.stdout)
    print(f"{len(rows)} rows", file=sys.stderr)


if __name__ == "__main__":
    main()
