#!/usr/bin/env python3
"""Xuất feature từ Prometheus ra CSV để train / đánh giá detector.

python3 -m detector.export_metrics --minutes 60 > data/normal.csv
python3 -m detector.export_metrics --minutes 10 --label redis-stuck > data/redis-stuck.csv

Chạy từ thư mục gốc của repo. Mỗi dòng = 1 phút (đổi bằng --step).
"""
import argparse
import sys
import time

from detector.features import COLUMNS, query_range, write_csv


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--prom", default="http://127.0.0.1:30090")
    ap.add_argument("--minutes", type=float, default=60)
    ap.add_argument("--step", type=int, default=60, help="giây giữa hai dòng")
    ap.add_argument("--label", default="", help="ghi thêm cột label (normal, slow-release, ...)")
    a = ap.parse_args()
    end = time.time()
    rows = query_range(a.prom, end - 60 * a.minutes, end, a.step)
    if a.label:
        for r in rows:
            r["label"] = a.label
        COLUMNS.append("label")
    write_csv(rows, sys.stdout)
    print(f"{len(rows)} rows", file=sys.stderr)


if __name__ == "__main__":
    main()
