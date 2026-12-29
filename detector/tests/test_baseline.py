"""Test offline cho detector mẫu: không cần Prometheus."""
from detector.baseline import build_alert, is_anomaly
from detector.features import FEATURES

NORMAL = [{"req_rate": 3.0, "error_pct": 0.0, "latency_p95": 0.05, "memory_mb": 40.0, "redis_up": 1.0} for _ in range(30)]


def test_normal_is_quiet():
    hit, _, _ = is_anomaly(NORMAL, dict(NORMAL[0]))
    assert not hit


def test_slow_release_is_caught_by_zscore():
    hit, feature, detail = is_anomaly(NORMAL, {**NORMAL[0], "latency_p95": 2.0})
    assert hit and feature == "latency_p95" and detail["rule"] == "z-score"


def test_redis_down_is_caught_by_hard_limit():
    hit, feature, detail = is_anomaly(NORMAL, {**NORMAL[0], "redis_up": 0.0, "error_pct": 30.0})
    assert hit and feature == "error_pct" and detail["rule"] == "hard-limit"


def test_not_enough_history_means_no_zscore_alarm():
    hit, _, _ = is_anomaly(NORMAL[:3], {**NORMAL[0], "latency_p95": 2.0})
    assert not hit


def test_alert_contract_fields():
    alert = build_alert("latency_p95", {"value": 2.0, "normal": 0.05}, 1_700_000_000, NORMAL[0])
    assert {"source", "namespace", "deployment", "metric", "value", "normal", "started_at", "detail", "snapshot"} <= set(alert)
    assert alert["deployment"] == "shop-api" and set(alert["snapshot"]) == set(FEATURES)
