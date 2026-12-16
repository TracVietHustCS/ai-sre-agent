"""Test tool đọc với client Kubernetes giả, dùng model V1* thật để bắt sai tên trường."""
from datetime import datetime, timedelta, timezone
from unittest.mock import MagicMock

import pytest
from kubernetes import client as k
from kubernetes.client.rest import ApiException

from app.tools import read
from app.tools.read import READ_TOOLS

NOW = datetime.now(timezone.utc)


@pytest.fixture
def core(monkeypatch):
    fake = MagicMock()
    monkeypatch.setattr(read.kube, "_core", fake)
    monkeypatch.setattr(read.kube, "_apps", MagicMock())
    monkeypatch.setattr(read.kube, "_loaded", True)
    return fake


def _pod(name="web-7d9f-abcde", phase="Pending", waiting=None, node=None,
         node_selector=None, conditions=None, last_state=None, env_from=None):
    state = k.V1ContainerState(waiting=k.V1ContainerStateWaiting(reason=waiting)) if waiting else \
        k.V1ContainerState(running=k.V1ContainerStateRunning())
    return k.V1Pod(
        metadata=k.V1ObjectMeta(name=name, namespace="demo", owner_references=[
            k.V1OwnerReference(api_version="apps/v1", kind="ReplicaSet", name="web-7d9f", uid="1")]),
        spec=k.V1PodSpec(node_name=node, node_selector=node_selector, containers=[
            k.V1Container(name="web", image="nginx:1.27", env_from=env_from,
                          resources=k.V1ResourceRequirements(limits={"memory": "48Mi"}))]),
        status=k.V1PodStatus(phase=phase, conditions=conditions, container_statuses=[
            k.V1ContainerStatus(name="web", image="nginx:1.27", image_id="", ready=False,
                                restart_count=3, state=state, last_state=last_state)]),
    )


# ---------------------------------------------------------------- schema mà LLM nhìn thấy

def test_seven_tools_with_unique_names():
    names = [t.name for t in READ_TOOLS]
    assert len(names) == 7 and len(set(names)) == 7


def test_schema_has_param_descriptions_from_docstring():
    schema = read.get_pod_logs.args
    assert set(schema) == {"namespace", "pod_name", "previous", "container"}
    assert "crashed" in schema["previous"]["description"]
    assert schema["previous"]["default"] is False
    assert "Args:" not in read.get_pod_logs.description      # phần Args đã được tách khỏi mô tả


def test_every_tool_param_is_described():
    for t in READ_TOOLS:
        for name, spec in t.args.items():
            assert spec.get("description"), f"{t.name}.{name} has no description"


# ---------------------------------------------------------------- hành vi

def test_list_pods_shows_waiting_reason(core):
    core.list_namespaced_pod.return_value = k.V1PodList(items=[_pod(waiting="ImagePullBackOff")])
    out = read.list_pods.invoke({"namespace": "demo"})
    assert "web-7d9f-abcde | Pending | 0/1 | 3 | ImagePullBackOff | -" in out


def test_events_filtered_on_server_and_newest_first(core):
    old = k.CoreV1Event(metadata=k.V1ObjectMeta(name="a"), involved_object=k.V1ObjectReference(),
                        type="Normal", reason="Scheduled", message="old", last_timestamp=NOW - timedelta(hours=2))
    new = k.CoreV1Event(metadata=k.V1ObjectMeta(name="b"), involved_object=k.V1ObjectReference(),
                        type="Warning", reason="FailedScheduling", count=4,
                        message="0/1 nodes are available: 1 node(s) didn't match Pod's node affinity/selector.",
                        last_timestamp=NOW - timedelta(minutes=5))
    core.list_namespaced_event.return_value = k.CoreV1EventList(items=[old, new])
    out = read.get_pod_events.invoke({"namespace": "demo", "pod_name": "web-7d9f-abcde"})
    core.list_namespaced_event.assert_called_once_with("demo", field_selector="involvedObject.name=web-7d9f-abcde")
    assert out.index("FailedScheduling") < out.index("Scheduled |")
    assert "5m | Warning | FailedScheduling | x4" in out


def test_describe_pod_shows_selector_condition_oom_and_configmap(core):
    pod = _pod(
        node_selector={"disktype": "ssd"},
        conditions=[k.V1PodCondition(type="PodScheduled", status="False", reason="Unschedulable", message="0/1 nodes match")],
        last_state=k.V1ContainerState(terminated=k.V1ContainerStateTerminated(reason="OOMKilled", exit_code=137)),
        env_from=[k.V1EnvFromSource(config_map_ref=k.V1ConfigMapEnvSource(name="app-config"))],
    )
    core.read_namespaced_pod.return_value = pod
    out = read.describe_pod.invoke({"namespace": "demo", "pod_name": "web-7d9f-abcde"})
    assert "NodeSelector: disktype=ssd" in out
    assert "Condition PodScheduled=False: Unschedulable" in out
    assert "Last state: Terminated: OOMKilled exitCode=137" in out
    assert "Env from: configmap/app-config" in out
    assert "Owner: ReplicaSet/web-7d9f" in out
    assert "memory=48Mi" in out


def test_logs_previous_flag_reaches_api(core):
    core.read_namespaced_pod_log.return_value = "panic: boom"
    out = read.get_pod_logs.invoke({"namespace": "demo", "pod_name": "p", "previous": True})
    core.read_namespaced_pod_log.assert_called_once_with("p", "demo", tail_lines=60, previous=True)
    assert "previous (crashed)" in out and "panic: boom" in out


def test_list_nodes_shows_labels_and_taints(core):
    node = k.V1Node(
        metadata=k.V1ObjectMeta(name="k3s-node", labels={"kubernetes.io/hostname": "k3s-node"}),
        spec=k.V1NodeSpec(taints=[k.V1Taint(key="dedicated", value="gpu", effect="NoSchedule")]),
        status=k.V1NodeStatus(allocatable={"cpu": "4", "memory": "8Gi"},
                              conditions=[k.V1NodeCondition(type="Ready", status="True")]),
    )
    core.list_node.return_value = k.V1NodeList(items=[node])
    out = read.list_nodes.invoke({})
    assert "k3s-node: Ready=True  cpu=4  memory=8Gi" in out
    assert "labels: kubernetes.io/hostname=k3s-node" in out
    assert "taints: dedicated=gpu:NoSchedule" in out


def test_secret_values_never_leak(core):
    core.list_namespaced_config_map.return_value = k.V1ConfigMapList(items=[])
    core.list_namespaced_secret.return_value = k.V1SecretList(items=[
        k.V1Secret(metadata=k.V1ObjectMeta(name="db"), type="Opaque", data={"password": "c3VwZXJzZWNyZXQ="})])
    core.list_namespaced_service.return_value = k.V1ServiceList(items=[])
    core.list_namespaced_persistent_volume_claim.return_value = k.V1PersistentVolumeClaimList(items=[])
    out = read.list_namespace_resources.invoke({"namespace": "demo"})
    assert "db(Opaque)" in out
    assert "c3VwZXJzZWNyZXQ=" not in out and "password" not in out


def test_api_error_becomes_text_not_exception(core):
    core.read_namespaced_pod.side_effect = ApiException(status=404, reason="Not Found")
    core.read_namespaced_pod.side_effect.body = '{"message": "pods \\"web-x\\" not found"}'
    out = read.describe_pod.invoke({"namespace": "demo", "pod_name": "web-x"})
    assert out.startswith("Error 404 Not Found") and "web-x" in out


def test_long_output_is_truncated(core):
    core.read_namespaced_pod_log.return_value = "x" * 10_000
    out = read.get_pod_logs.invoke({"namespace": "demo", "pod_name": "p"})
    assert "[truncated" in out and len(out) < 4200
