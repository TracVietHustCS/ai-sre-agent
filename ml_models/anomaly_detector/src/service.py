#!/usr/bin/env python3
"""Unified anomaly detector runner: Prometheus -> ML (IF v2) / baseline -> POST /api/alerts.

Chạy từ thư mục ml_models/anomaly_detector:
    python -m src.service --dry-run                 # mặc định: Isolation Forest v2, chỉ in
    python -m src.service                           # gửi cảnh báo tới agent-backend
    python -m src.service --mode baseline --dry-run # chạy mốc thống kê z-score để so sánh
"""
from __future__ import annotations

import argparse
import json
import math
import time
from pathlib import Path

import numpy as np

from .baseline import build_alert, is_anomaly as baseline_is_anomaly, send_alert
from .features import minutes_ago, query_range, query_snapshot
from .predict import AnomalyPredictor, DEFAULT_ARTIFACT


def _top_contributing_feature(
    predictor: AnomalyPredictor,
    metrics: dict[str, float],
) -> tuple[str, float, float, float]:
    """Chọn feature lệch chuẩn mạnh nhất so với StandardScaler train NORMAL."""
    best_name = predictor.feature_names[0]
    best_abs_z = -1.0
    best_z = 0.0
    best_val = float(metrics[best_name])
    best_mean = float(predictor.mean[0])

    for idx, name in enumerate(predictor.feature_names):
        val = float(metrics[name])
        mean = float(predictor.mean[idx])
        scale = float(predictor.scale[idx]) or 1.0
        z = (val - mean) / scale
        if abs(z) > best_abs_z:
            best_abs_z = abs(z)
            best_z = z
            best_name = name
            best_val = val
            best_mean = mean
    return best_name, best_val, best_mean, best_z


def evaluate_ml(
    predictor: AnomalyPredictor,
    current: dict[str, float | None],
    *,
    stream_id: str = "demo/shop-api",
    threshold_override: float | None = None,
    fill_missing_zero: bool = False,
) -> tuple[bool, str, dict]:
    """Chấm điểm một snapshot Prometheus bằng AnomalyPredictor (Isolation Forest v2).

    Trả về cùng chữ ký với baseline.is_anomaly: (is_anomaly, feature, detail).
    """
    missing: list[str] = []
    metrics: dict[str, float] = {}
    for name in predictor.feature_names:
        val = current.get(name)
        if val is None or isinstance(val, bool) or not isinstance(val, (int, float)) or not math.isfinite(val):
            missing.append(name)
            if fill_missing_zero:
                metrics[name] = 0.0
        else:
            metrics[name] = float(val)

    if missing and not fill_missing_zero:
        return (
            False,
            "",
            {
                "rule": "isolation-forest-v2",
                "status": "insufficient_data",
                "missing_features": missing,
            },
        )

    res = predictor.predict_one(metrics, stream_id=stream_id)
    threshold = float(threshold_override) if threshold_override is not None else float(res["threshold"])
    hit = float(res["smoothed_score"]) > threshold

    top_feature, top_val, top_mean, top_z = _top_contributing_feature(predictor, metrics)
    detail: dict = {
        "rule": "isolation-forest-v2",
        "value": top_val,
        "normal": round(top_mean, 4),
        "z_scaled": round(top_z, 2),
        "raw_score": round(float(res["raw_score"]), 6),
        "smoothed_score": round(float(res["smoothed_score"]), 6),
        "threshold": round(threshold, 6),
        "window_filled": int(res["window_filled"]),
        "smoothing_window": int(res["smoothing_window"]),
    }
    if missing:
        detail["filled_zero_features"] = missing

    return (hit, top_feature if hit else "", detail)


def adapt_predictor_scaler(
    predictor: AnomalyPredictor,
    history: list[dict],
    *,
    min_points: int = 10,
) -> dict:
    """Hiệu chỉnh lại mean/scale của AnomalyPredictor theo lịch sử NORMAL của cluster hiện tại.

    Không train lại Isolation Forest trong detector.joblib; chỉ đưa phân bố bình thường
    của môi trường mới (vd shop-api ~40MB) về tâm z ≈ 0 của không gian chuẩn hoá.
    """
    adapted: dict[str, dict[str, float]] = {}
    skipped: list[str] = []
    new_mean = predictor.mean.copy()
    new_scale = predictor.scale.copy()

    for idx, name in enumerate(predictor.feature_names):
        vals = [
            float(row[name])
            for row in history
            if name in row
            and row[name] is not None
            and not isinstance(row[name], bool)
            and isinstance(row[name], (int, float))
            and math.isfinite(row[name])
        ]
        if len(vals) < min_points:
            skipped.append(name)
            continue
        arr = np.asarray(vals, dtype=float)
        center = float(np.median(arr))
        sd = float(np.std(arr))
        scale = 1.0 if (center == 0.0 and sd == 0.0) else max(sd, 0.05 * abs(center), 1e-6)
        new_mean[idx] = center
        new_scale[idx] = scale
        adapted[name] = {"mean": round(center, 6), "scale": round(scale, 6), "n": len(vals)}

    predictor.mean = new_mean
    predictor.scale = new_scale
    predictor.reset_stream()
    return {"adapted": adapted, "skipped": skipped, "history_rows": len(history)}


def build_arg_parser(default_mode: str = "ml") -> argparse.ArgumentParser:
    ap = argparse.ArgumentParser(description="Anomaly detector service (Prometheus -> POST /api/alerts)")
    ap.add_argument(
        "--mode",
        choices=("ml", "baseline"),
        default=default_mode,
        help="ml = Isolation Forest v2 (mặc định), baseline = thống kê z-score",
    )
    ap.add_argument("--artifact", type=Path, default=DEFAULT_ARTIFACT, help="đường dẫn detector.joblib (mode=ml)")
    ap.add_argument(
        "--threshold",
        type=float,
        default=None,
        help="ghi đè ngưỡng smoothed_score cho mode=ml (mặc định dùng ngưỡng trong artifact)",
    )
    ap.add_argument(
        "--fill-missing-zero",
        action="store_true",
        help="thay thế metric bị thiếu/NaN bằng 0.0 khi suy luận ML (mặc định bỏ qua mốc thiếu dữ liệu)",
    )
    ap.add_argument(
        "--adapt-normal",
        action="store_true",
        help="tự hiệu chỉnh mean/scale theo lịch sử --history-min phút NORMAL từ Prometheus khi khởi động",
    )
    ap.add_argument(
        "--adapt-min-points",
        type=int,
        default=10,
        help="số điểm lịch sử tối thiểu cho mỗi feature khi dùng --adapt-normal",
    )
    ap.add_argument("--prom", default="http://127.0.0.1:30090")
    ap.add_argument("--backend", default="http://127.0.0.1:8000")
    ap.add_argument("--namespace", default="demo")
    ap.add_argument("--deployment", default="shop-api")
    ap.add_argument("--interval", type=int, default=30, help="giây giữa hai lần kiểm tra")
    ap.add_argument("--confirm", type=int, default=2, help="số lần bất thường liên tiếp mới báo")
    ap.add_argument("--history-min", type=int, default=30, help="phút lịch sử để tính 'bình thường' (mode=baseline)")
    ap.add_argument("--resend", type=int, default=120, help="giây tối thiểu giữa hai lần gửi cùng cảnh báo")
    ap.add_argument("--dry-run", action="store_true")
    ap.add_argument("--once", action="store_true", help="kiểm tra một lần rồi thoát (để test)")
    return ap


def run_cli(default_mode: str = "ml", argv: list[str] | None = None) -> None:
    a = build_arg_parser(default_mode=default_mode).parse_args(argv)
    predictor = AnomalyPredictor(a.artifact) if a.mode == "ml" else None
    source = "anomaly-detector-if-v2" if a.mode == "ml" else "baseline-detector"
    stream_id = f"{a.namespace}/{a.deployment}"

    if a.mode == "ml" and a.adapt_normal:
        assert predictor is not None
        try:
            hist = query_range(a.prom, minutes_ago(a.history_min + 1), minutes_ago(1), 60)
            info = adapt_predictor_scaler(predictor, hist, min_points=a.adapt_min_points)
            print(
                f"{time.strftime('%H:%M:%S')} adapt-normal: adapted={len(info['adapted'])} "
                f"skipped={info['skipped']} rows={info['history_rows']}",
                flush=True,
            )
        except Exception as exc:  # noqa: BLE001
            print(f"{time.strftime('%H:%M:%S')} adapt-normal failed (using bundled scaler): {exc}", flush=True)

    streak, started_at, last_sent = 0, None, 0.0
    while True:
        now = time.time()
        try:
            current = query_snapshot(a.prom)
            if a.mode == "ml":
                assert predictor is not None
                hit, feature, detail = evaluate_ml(
                    predictor,
                    current,
                    stream_id=stream_id,
                    threshold_override=a.threshold,
                    fill_missing_zero=a.fill_missing_zero,
                )
            else:
                history = query_range(a.prom, minutes_ago(a.history_min + 1), minutes_ago(1), 60)
                hit, feature, detail = baseline_is_anomaly(history, current)
        except Exception as exc:  # noqa: BLE001
            print(f"{time.strftime('%H:%M:%S')} prometheus error: {exc}", flush=True)
            hit, feature, detail = False, "", {}
            current = {}

        if hit:
            streak += 1
            started_at = started_at or now
            print(
                f"{time.strftime('%H:%M:%S')} anomaly [{a.mode}] {feature} {detail} (streak {streak}/{a.confirm})",
                flush=True,
            )
            if streak >= a.confirm and now - last_sent >= a.resend:
                alert = build_alert(
                    feature,
                    detail,
                    started_at,
                    current,
                    source=source,
                    namespace=a.namespace,
                    deployment=a.deployment,
                )
                if a.dry_run:
                    print("would send:", json.dumps(alert, ensure_ascii=False), flush=True)
                else:
                    print("send:", send_alert(a.backend, alert), flush=True)
                last_sent = now
        else:
            if streak:
                print(f"{time.strftime('%H:%M:%S')} back to normal", flush=True)
            streak, started_at = 0, None
            summary = {k: (round(v, 3) if isinstance(v, (int, float)) else None) for k, v in current.items()}
            extra = f" detail={detail}" if detail.get("status") == "insufficient_data" else ""
            print(f"{time.strftime('%H:%M:%S')} ok [{a.mode}]{extra} {json.dumps(summary)}", flush=True)

        if a.once:
            return
        time.sleep(a.interval)


def main() -> None:
    run_cli(default_mode="ml")


if __name__ == "__main__":
    main()
