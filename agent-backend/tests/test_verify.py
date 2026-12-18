"""verify_deployment: đạt chỉ khi rollout xong + pod Ready + không restart thêm trong khoảng ổn định.
Đồng hồ giả: không phải chờ thật.
"""
from unittest.mock import MagicMock

import pytest
from kubernetes import client as k

from app.agent import nodes


class Clock:
    def __init__(self):
        self.t = 0.0

    def now(self):
        return self.t

    def sleep(self, s):
        self.t += s


def _dep(updated=1, available=1, generation=2, observed=2):
    return k.V1Deployment(
        metadata=k.V1ObjectMeta(name="web", generation=generation),
        spec=k.V1DeploymentSpec(
            replicas=1,
            selector=k.V1LabelSelector(match_labels={"app": "web"}),
            template=k.V1PodTemplateSpec(),
        ),
        status=k.V1DeploymentStatus(
            updated_replicas=updated,
            available_replicas=available,
            observed_generation=observed,
        ),
    )


def _pod(name="web-1", ready=True, restarts=0, waiting=None):
    state = k.V1ContainerState(waiting=k.V1ContainerStateWaiting(reason=waiting)) if waiting else None
    return k.V1Pod(
        metadata=k.V1ObjectMeta(name=name),
        status=k.V1PodStatus(
            conditions=[k.V1PodCondition(type="Ready", status="True" if ready else "False")],
            container_statuses=[
                k.V1ContainerStatus(
                    name="app",
                    image="",
                    image_id="",
                    ready=ready,
                    restart_count=restarts,
                    state=state,
                )
            ],
        ),
    )


@pytest.fixture
def cluster(monkeypatch):
    clock, apps, core = Clock(), MagicMock(), MagicMock()
    monkeypatch.setattr(nodes, "_now", clock.now)
    monkeypatch.setattr(nodes, "_sleep", clock.sleep)
    monkeypatch.setattr(nodes.kube, "_apps", apps)
    monkeypatch.setattr(nodes.kube, "_core", core)
    monkeypatch.setattr(nodes.kube, "_loaded", True)
    for var, val in (("VERIFY_TIMEOUT_S", "90"), ("VERIFY_STABLE_S", "30"), ("VERIFY_POLL_S", "5")):
        monkeypatch.setenv(var, val)
    apps.read_namespaced_deployment.return_value = _dep()
    return clock, apps, core


def test_passes_when_ready_and_stable(cluster):
    clock, apps, core = cluster
    core.list_namespaced_pod.return_value = k.V1PodList(items=[_pod()])
    r = nodes.verify_deployment("demo", "web")
    assert r["ok"] and "không restart thêm trong 30s" in r["reason"]
    assert 30 <= clock.t < 45                                           # chờ đủ khoảng ổn định rồi dừng


def test_fails_when_pod_keeps_restarting(cluster):
    clock, apps, core = cluster
    count = {"n": 0}

    def restarting(ns, label_selector):
        count["n"] += 1                                                 # Ready lúc kiểm tra, nhưng cứ restart
        return k.V1PodList(items=[_pod(restarts=count["n"])])

    core.list_namespaced_pod.side_effect = restarting
    r = nodes.verify_deployment("demo", "web")
    assert not r["ok"] and "đang chờ ổn định" in r["reason"] and clock.t >= 90


def test_fails_with_waiting_reason(cluster):
    clock, apps, core = cluster
    core.list_namespaced_pod.return_value = k.V1PodList(items=[_pod(ready=False, waiting="CrashLoopBackOff")])
    r = nodes.verify_deployment("demo", "web")
    assert not r["ok"] and "CrashLoopBackOff" in r["reason"]


def test_waits_for_rollout(cluster):
    clock, apps, core = cluster
    apps.read_namespaced_deployment.return_value = _dep(updated=0)
    r = nodes.verify_deployment("demo", "web")
    assert not r["ok"] and "mới cập nhật 0/1" in r["reason"]


def test_pod_replaced_resets_the_stable_window(cluster):
    clock, apps, core = cluster
    seq = iter([[_pod("old")]] * 3 + [[_pod("new")]] * 20)
    core.list_namespaced_pod.side_effect = lambda ns, label_selector: k.V1PodList(items=next(seq))
    r = nodes.verify_deployment("demo", "web")
    assert r["ok"] and clock.t >= 45                                    # đồng hồ ổn định tính lại từ pod mới
