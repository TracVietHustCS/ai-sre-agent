#!/usr/bin/env python3
"""Detector MẪU: thống kê đơn giản, không học máy. Mục đích:
- chốt hợp đồng với agent (dạng cảnh báo gửi tới POST /api/alerts),
- làm mốc so sánh cho model của nhóm (model tốt phải phát hiện nhanh hơn hoặc ít báo nhầm hơn).

Model của nhóm chỉ cần thay hàm is_anomaly(history, current); mọi thứ còn lại giữ nguyên.

python3 -m detector.baseline --dry-run          # chỉ in, không gửi
python3 -m detector.baseline                    # gửi cảnh báo tới agent-backend
"""
from __future__ import annotations

import argparse
import json
import statistics
import time
import urllib.error
import urllib.request
from datetime import datetime, timezone

from detector.features import FEATURES, minutes_ago, query_now, query_range

# ----------------------------------------------------------------------------- luật
# Mỗi feature: (ngưỡng tuyệt đối, hướng). Vượt ngưỡng là bất thường ngay, không cần lịch sử.
HARD_LIMITS = {
    "error_pct": (5.0, "above"),      # hơn 5% request lỗi
    "redis_up": (0.5, "below"),       # mất Redis
}
Z_LIMIT = 3.0                          # lệch quá 3 độ lệch chuẩn so với 30 phút trước
MIN_HISTORY = 10                       # cần ít nhất 10 điểm lịch sử mới dám so


def is_anomaly(history: list[dict], current: dict) -> tuple[bool, str, dict]:
    """Trả về (có bất thường không, feature gây ra, chi tiết). Thay hàm này bằng model của nhóm."""
    for name, (limit, side) in HARD_LIMITS.items():
        v = current.get(name)
        if v is None:
            continue
        if (side == "above" and v > limit) or (side == "below" and v < limit):
            return True, name, {"value": v, "limit": limit, "rule": "hard-limit"}

    for name in ("latency_p95", "memory_mb", "req_rate"):
        v = current.get(name)
        past = [h[name] for h in history if h.get(name) is not None]
        if v is None or len(past) < MIN_HISTORY:
            continue
        center, sd = statistics.median(past), statistics.pstdev(past)   # median: vài điểm lỗi cũ không kéo "bình thường" lên
        sd = max(sd, 0.05 * abs(center), 1e-6)       # tránh sd ~ 0 khi lịch sử quá phẳng
        z = (v - center) / sd
        if z > Z_LIMIT:                              # chỉ bắt chiều tăng: chậm hơn, ăn RAM hơn, đông hơn
            return True, name, {"value": v, "normal": round(center, 4), "z": round(z, 2), "rule": "z-score"}
    return False, "", {}


# ----------------------------------------------------------------------------- cảnh báo
def build_alert(feature: str, detail: dict, started_at: float, current: dict) -> dict:
    """ĐÂY LÀ HỢP ĐỒNG với agent-backend (A6, POST /api/alerts). Không đổi tên trường."""
    return {
        "source": "baseline-detector",
        "namespace": "demo",
        "deployment": "shop-api",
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


# ----------------------------------------------------------------------------- vòng lặp
def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--prom", default="http://127.0.0.1:30090")
    ap.add_argument("--backend", default="http://127.0.0.1:8000")
    ap.add_argument("--interval", type=int, default=30, help="giây giữa hai lần kiểm tra")
    ap.add_argument("--confirm", type=int, default=2, help="số lần bất thường liên tiếp mới báo")
    ap.add_argument("--history-min", type=int, default=30, help="phút lịch sử để tính 'bình thường'")
    ap.add_argument("--resend", type=int, default=120, help="giây tối thiểu giữa hai lần gửi cùng cảnh báo")
    ap.add_argument("--dry-run", action="store_true")
    ap.add_argument("--once", action="store_true", help="kiểm tra một lần rồi thoát (để test)")
    a = ap.parse_args()

    streak, started_at, last_sent = 0, None, 0.0
    while True:
        now = time.time()
        try:
            current = {name: query_now(a.prom, name) for name in FEATURES}
            history = query_range(a.prom, minutes_ago(a.history_min + 1), minutes_ago(1), 60)
            hit, feature, detail = is_anomaly(history, current)
        except Exception as exc:  # noqa: BLE001
            print(f"{time.strftime('%H:%M:%S')} prometheus error: {exc}", flush=True)
            hit, feature, detail = False, "", {}
        if hit:
            streak += 1
            started_at = started_at or now
            print(f"{time.strftime('%H:%M:%S')} anomaly {feature} {detail} (streak {streak}/{a.confirm})", flush=True)
            if streak >= a.confirm and now - last_sent >= a.resend:
                alert = build_alert(feature, detail, started_at, current)
                if a.dry_run:
                    print("would send:", json.dumps(alert, ensure_ascii=False), flush=True)
                else:
                    print("send:", send_alert(a.backend, alert), flush=True)
                last_sent = now
        else:
            if streak:
                print(f"{time.strftime('%H:%M:%S')} back to normal", flush=True)
            streak, started_at = 0, None
            print(
                f"{time.strftime('%H:%M:%S')} ok {json.dumps({k: (round(v, 3) if v is not None else None) for k, v in current.items()})}",
                flush=True,
            )
        if a.once:
            return
        time.sleep(a.interval)


if __name__ == "__main__":
    main()
