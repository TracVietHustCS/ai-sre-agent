#!/usr/bin/env python3
"""Detector thống kê (baseline z-score) và hợp đồng cảnh báo POST /api/alerts.

Dùng làm mốc so sánh với mô hình ML Isolation Forest v2 (src/service.py).

Chạy từ thư mục ml_models/anomaly_detector:
    python -m src.baseline --dry-run
    python -m src.baseline
"""
from __future__ import annotations

import json
import statistics
import urllib.error
import urllib.request
from datetime import datetime, timezone

from .features import FEATURES

# ----------------------------------------------------------------------------- luật baseline
HARD_LIMITS: dict[str, tuple[float, str]] = {}  # No universal absolute thresholds for the 13-feature schema.
Z_LIMIT = 3.0        # lệch quá 3 độ lệch chuẩn so với cửa sổ lịch sử
MIN_HISTORY = 10     # cần ít nhất 10 điểm lịch sử mới dám so


def is_anomaly(history: list[dict], current: dict) -> tuple[bool, str, dict]:
    """Trả về (có bất thường không, feature gây ra, chi tiết) bằng luật thống kê z-score."""
    for name, (limit, side) in HARD_LIMITS.items():
        v = current.get(name)
        if v is None:
            continue
        if (side == "above" and v > limit) or (side == "below" and v < limit):
            return True, name, {"value": v, "limit": limit, "rule": "hard-limit"}

    for name in FEATURES:
        v = current.get(name)
        past = [h[name] for h in history if h.get(name) is not None]
        if v is None or len(past) < MIN_HISTORY:
            continue
        center, sd = statistics.median(past), statistics.pstdev(past)
        sd = max(sd, 0.05 * abs(center), 1e-6)
        z = (v - center) / sd
        if z > Z_LIMIT:
            return True, name, {"value": v, "normal": round(center, 4), "z": round(z, 2), "rule": "z-score"}
    return False, "", {}


# ----------------------------------------------------------------------------- hợp đồng cảnh báo
def build_alert(
    feature: str,
    detail: dict,
    started_at: float,
    current: dict,
    *,
    source: str = "baseline-detector",
    namespace: str = "demo",
    deployment: str = "shop-api",
) -> dict:
    """HỢP ĐỒNG với agent-backend (POST /api/alerts). Không đổi tên trường."""
    return {
        "source": source,
        "namespace": namespace,
        "deployment": deployment,
        "metric": feature,
        "value": detail.get("value"),
        "normal": detail.get("normal", detail.get("limit")),
        "started_at": datetime.fromtimestamp(started_at, timezone.utc).isoformat(),
        "detail": detail,
        "snapshot": {k: current.get(k) for k in FEATURES},
    }


def send_alert(backend: str, alert: dict) -> str:
    req = urllib.request.Request(
        f"{backend.rstrip('/')}/api/alerts",
        data=json.dumps(alert).encode(),
        headers={"Content-Type": "application/json"},
        method="POST",
    )
    try:
        with urllib.request.urlopen(req, timeout=10) as resp:
            return f"{resp.status} {resp.read().decode()[:200]}"
    except urllib.error.HTTPError as exc:
        return f"{exc.code} {exc.read().decode()[:200]}"
    except Exception as exc:  # noqa: BLE001
        return f"failed: {exc}"


def main() -> None:
    from .service import run_cli

    run_cli(default_mode="baseline")


if __name__ == "__main__":
    main()
