"""Thirteen Prometheus features, aggregated for the demo shop-api workload."""
from __future__ import annotations

import csv
import json
import math
import sys
import time
import urllib.parse
import urllib.request

FEATURES: dict[str, str] = {
    "cpu_usage_cores": 'sum(rate(container_cpu_usage_seconds_total{namespace="demo",container="shop-api"}[1m]))',
    "memory_working_set_mb": (
        'sum(container_memory_working_set_bytes{namespace="demo",container="shop-api"}) / 1048576'
    ),
    "memory_failure_rate": 'sum(rate(container_memory_failcnt{namespace="demo",container="shop-api"}[1m]))',
    "network_receive_bps": (
        'sum(rate(container_network_receive_bytes_total{namespace="demo",pod=~"shop-api-.*",interface!="lo"}[1m]))'
    ),
    "network_transmit_bps": (
        'sum(rate(container_network_transmit_bytes_total{namespace="demo",pod=~"shop-api-.*",interface!="lo"}[1m]))'
    ),
    "network_receive_error_rate": (
        'sum(rate(container_network_receive_errors_total{namespace="demo",pod=~"shop-api-.*",interface!="lo"}[1m]))'
    ),
    "network_transmit_error_rate": (
        'sum(rate(container_network_transmit_errors_total{namespace="demo",pod=~"shop-api-.*",interface!="lo"}[1m]))'
    ),
    "network_receive_drop_rate": (
        'sum(rate(container_network_receive_packets_dropped_total{namespace="demo",pod=~"shop-api-.*",interface!="lo"}[1m]))'
    ),
    "network_transmit_drop_rate": (
        'sum(rate(container_network_transmit_packets_dropped_total{namespace="demo",pod=~"shop-api-.*",interface!="lo"}[1m]))'
    ),
    "disk_io_rate": 'sum(rate(container_fs_io_time_seconds_total{namespace="demo",container="shop-api"}[1m]))',
    "disk_write_rate": 'sum(rate(container_fs_write_seconds_total{namespace="demo",container="shop-api"}[1m]))',
    "req_rate": "sum(rate(shop_http_request_duration_seconds_count[1m]))",
    "latency_avg": (
        "sum(rate(shop_http_request_duration_seconds_sum[1m])) / "
        "sum(rate(shop_http_request_duration_seconds_count[1m]))"
    ),
}
COLUMNS = ["timestamp", *FEATURES]


def _get(prom_url: str, path: str, params: dict) -> dict:
    url = f"{prom_url.rstrip('/')}{path}?{urllib.parse.urlencode(params)}"
    with urllib.request.urlopen(url, timeout=30) as resp:
        data = json.load(resp)
    if data.get("status") != "success":
        raise RuntimeError(f"Prometheus error: {data}")
    return data["data"]


def query_now(prom_url: str, name: str, at: float | None = None) -> float | None:
    """Giá trị của một feature tại thời điểm at (mặc định: bây giờ). None nếu chưa có dữ liệu."""
    params = {"query": FEATURES[name]}
    if at is not None:
        params["time"] = f"{at:.3f}"
    result = _get(prom_url, "/api/v1/query", params)["result"]
    if not result:
        return None
    v = float(result[0]["value"][1])
    return None if not math.isfinite(v) else v  # NaN -> None


def query_snapshot(prom_url: str, at: float | None = None) -> dict[str, float | None]:
    """Đọc toàn bộ 13 feature tại thời điểm at (mặc định: bây giờ)."""
    return {name: query_now(prom_url, name, at=at) for name in FEATURES}


def query_range(prom_url: str, start: float, end: float, step_s: int = 60) -> list[dict]:
    """Bảng feature theo thời gian: mỗi dòng một mốc step_s giây, các cột như COLUMNS."""
    series: dict[str, dict[float, float]] = {}
    for name, expr in FEATURES.items():
        result = _get(
            prom_url,
            "/api/v1/query_range",
            {"query": expr, "start": f"{start:.0f}", "end": f"{end:.0f}", "step": step_s},
        )["result"]
        points = {}
        for s in result:
            for ts, val in s["values"]:
                v = float(val)
                if math.isfinite(v):
                    points[float(ts)] = v
        series[name] = points
    stamps = sorted(set().union(*(s.keys() for s in series.values())))
    return [{"timestamp": int(ts), **{n: series[n].get(ts) for n in FEATURES}} for ts in stamps]


def write_csv(rows: list[dict], out=sys.stdout) -> None:
    columns = COLUMNS + (["label"] if any("label" in r for r in rows) else [])
    w = csv.DictWriter(out, fieldnames=columns)
    w.writeheader()
    for r in rows:
        w.writerow(
            {
                k: ("" if r.get(k) is None else (f"{r[k]:.4f}" if isinstance(r[k], float) else r[k]))
                for k in columns
            }
        )


def minutes_ago(n: float) -> float:
    return time.time() - 60 * n
