"""Test offline cho detector baseline (z-score) và hợp đồng cảnh báo."""
from src.baseline import build_alert, is_anomaly
from src.features import FEATURES

NORMAL = [
    {**dict.fromkeys(FEATURES, 0.0), "req_rate": 3.0, "latency_avg": 0.05, "memory_working_set_mb": 40.0}
    for _ in range(30)
]


def test_normal_is_quiet():
    hit, _, _ = is_anomaly(NORMAL, dict(NORMAL[0]))
    assert not hit


def test_slow_release_is_caught_by_zscore():
    hit, feature, detail = is_anomaly(NORMAL, {**NORMAL[0], "latency_avg": 2.0})
    assert hit and feature == "latency_avg" and detail["rule"] == "z-score"


def test_network_errors_are_caught():
    hit, feature, detail = is_anomaly(NORMAL, {**NORMAL[0], "network_receive_error_rate": 2.0})
    assert hit and feature == "network_receive_error_rate"


def test_not_enough_history_means_no_zscore_alarm():
    hit, _, _ = is_anomaly(NORMAL[:3], {**NORMAL[0], "latency_avg": 2.0})
    assert not hit


def test_alert_contract_fields():
    alert = build_alert("latency_avg", {"value": 2.0, "normal": 0.05}, 1_700_000_000, NORMAL[0])
    assert {"source", "namespace", "deployment", "metric", "value", "normal", "started_at", "detail", "snapshot"} <= set(alert)
    assert alert["deployment"] == "shop-api" and set(alert["snapshot"]) == set(FEATURES)
