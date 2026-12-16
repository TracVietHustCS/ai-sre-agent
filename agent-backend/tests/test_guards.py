"""guards.py không gọi API nên test thẳng, không cần cluster giả."""
import pytest

from app.tools import guards
from app.tools.write import CreateConfigMapArgs, PatchPodTemplateArgs, RolloutRestartArgs, RolloutUndoArgs


def patch(**p):
    return PatchPodTemplateArgs.model_validate({"namespace": "demo", "deployment": "web", "patch": p})


def container(**c):
    return patch(containers={"app": c})


def cm(data, name="app-config", ns="demo"):
    return CreateConfigMapArgs(namespace=ns, name=name, data=data)


BLOCKED = [
    ("namespace ngoài danh sách", "rollout_restart", RolloutRestartArgs(namespace="kube-system", deployment="x")),
    ("namespace default", "rollout_restart", RolloutRestartArgs(namespace="default", deployment="x")),
    ("sửa chính agent", "rollout_restart", RolloutRestartArgs(namespace="demo", deployment="agent-backend")),
    ("patch rỗng", "patch_pod_template", patch()),
    ("image không tag", "patch_pod_template", container(image="nginx")),
    ("image latest", "patch_pod_template", container(image="nginx:latest")),
    ("registry có port, không tag", "patch_pod_template", container(image="reg.local:5000/team/app")),
    ("memory quá trần", "patch_pod_template", container(resources={"limits": {"memory": "64Gi"}})),
    ("cpu quá trần", "patch_pod_template", container(resources={"limits": {"cpu": "8"}})),
    ("quantity sai", "patch_pod_template", container(resources={"limits": {"memory": "48Mii"}})),
    ("request > limit", "patch_pod_template",
     container(resources={"limits": {"memory": "64Mi"}, "requests": {"memory": "128Mi"}})),
    ("env bí mật", "patch_pod_template", container(env=[{"name": "DB_PASSWORD", "value": "123"}])),
    ("probe 2 kiểu", "patch_pod_template",
     container(livenessProbe={"httpGet": {"port": 80}, "tcpSocket": {"port": 80}})),
    ("probe không kiểu nào", "patch_pod_template", container(livenessProbe={"periodSeconds": 5})),
    ("probe port sai", "patch_pod_template", container(readinessProbe={"tcpSocket": {"port": 70000}})),
    ("probe chờ quá lâu", "patch_pod_template",
     container(readinessProbe={"tcpSocket": {"port": 80}, "initialDelaySeconds": 9999})),
    ("selector và xoá selector cùng lúc", "patch_pod_template",
     patch(nodeSelector={"a": "b"}, clearNodeSelector=True)),
    ("toleration Exists có value", "patch_pod_template",
     patch(tolerations=[{"key": "k", "operator": "Exists", "value": "v"}])),
    ("configmap tên sai", "create_configmap", cm({"a": "b"}, name="App_Config")),
    ("configmap rỗng", "create_configmap", cm({})),
    ("configmap quá nhiều key", "create_configmap", cm({f"k{i}": "v" for i in range(21)})),
    ("configmap quá to", "create_configmap", cm({"big": "x" * 5000})),
    ("configmap chứa bí mật", "create_configmap", cm({"api_key": "abc"})),
    ("undo revision âm", "rollout_undo", RolloutUndoArgs(namespace="demo", deployment="web", to_revision=0)),
]

ALLOWED = [
    ("bỏ nodeSelector", "patch_pod_template", patch(clearNodeSelector=True)),
    ("xoá một key selector", "patch_pod_template", patch(nodeSelector={"disktype": None})),
    ("đổi image có tag", "patch_pod_template", container(image="nginx:1.27")),
    ("image digest", "patch_pod_template", container(image="nginx@sha256:" + "a" * 64)),
    ("tăng memory", "patch_pod_template",
     container(resources={"limits": {"memory": "256Mi"}, "requests": {"memory": "128Mi"}})),
    ("probe tcp", "patch_pod_template", container(livenessProbe={"tcpSocket": {"port": 80}, "periodSeconds": 10})),
    ("toleration", "patch_pod_template",
     patch(tolerations=[{"key": "dedicated", "value": "gpu", "effect": "NoSchedule"}])),
    ("configmap thường", "create_configmap", cm({"mode": "production"})),
    ("undo mặc định", "rollout_undo", RolloutUndoArgs(namespace="demo", deployment="web")),
    ("restart", "rollout_restart", RolloutRestartArgs(namespace="demo", deployment="web")),
]


@pytest.mark.parametrize("label,tool,args", BLOCKED, ids=[b[0] for b in BLOCKED])
def test_blocked(label, tool, args):
    v = guards.check(tool, args)
    assert not v.ok and v.reason


@pytest.mark.parametrize("label,tool,args", ALLOWED, ids=[a[0] for a in ALLOWED])
def test_allowed(label, tool, args):
    v = guards.check(tool, args)
    assert v.ok, v.reason


def test_namespace_whitelist_comes_from_env(monkeypatch):
    monkeypatch.setenv("AGENT_WRITE_NAMESPACES", "demo,staging")
    assert guards.check("rollout_restart", RolloutRestartArgs(namespace="staging", deployment="x")).ok


def test_unknown_tool_is_blocked_by_default():
    assert not guards.check("delete_namespace", RolloutRestartArgs(namespace="demo", deployment="x")).ok
