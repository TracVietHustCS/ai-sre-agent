"""5 đặc trưng (feature) lấy từ Prometheus, dùng chung cho export CSV, detector mẫu và detector của nhóm.

Mỗi feature là một câu PromQL trả về đúng MỘT số tại một thời điểm. Thêm feature = thêm một dòng vào FEATURES.
"""
from __future__ import annotations

import csv
import json
import sys
import time
import urllib.parse
import urllib.request

FEATURES: dict[str, str] = {
    # request/giây, trung bình 1 phút
    "req_rate": "sum(rate(shop_http_requests_total[1m]))",
    # phần trăm request bị lỗi 5xx (0..100)
    "error_pct": '100 * sum(rate(shop_http_requests_total{status=~"5.."}[1m])) / clamp_min(sum(rate(shop_http_requests_total[1m])), 0.001)',
    # thời gian phản hồi p95, giây
    "latency_p95": "histogram_quantile(0.95, sum(rate(shop_http_request_duration_seconds_bucket[1m])) by (le))",
    # memory của container shop-api, MB
    "memory_mb": 'sum(container_memory_working_set_bytes{namespace="demo",container="shop-api"}) / 1048576',
    # 1 = shop-api nối được Redis, 0 = không
    "redis_up": "min(shop_redis_up)",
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
    return None if v != v else v          # NaN -> None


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
                if v == v:
                    points[float(ts)] = v
        series[name] = points
    stamps = sorted(set().union(*(s.keys() for s in series.values())))
    return [{"timestamp": int(ts), **{n: series[n].get(ts) for n in FEATURES}} for ts in stamps]


def write_csv(rows: list[dict], out=sys.stdout) -> None:
    w = csv.DictWriter(out, fieldnames=COLUMNS)
    w.writeheader()
    for r in rows:
        w.writerow({k: ("" if r.get(k) is None else (f"{r[k]:.4f}" if isinstance(r[k], float) else r[k])) for k in COLUMNS})


def minutes_ago(n: float) -> float:
    return time.time() - 60 * n
