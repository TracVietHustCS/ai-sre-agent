"""Test write.py với client Kubernetes giả: thứ tự 5 bước, dry-run trước, cách hoàn tác."""
from unittest.mock import MagicMock

import pytest
from kubernetes import client as k
from kubernetes.client.rest import ApiException

from app.tools import write
from app.tools.write import JSON_PATCH, SMP, WRITE_TOOLS, execute_write, undo


def _template(image="nginx:1.27-notreal", node_selector=None, hash_label=None):
    labels = {"app": "web"}
    if hash_label:
        labels["pod-template-hash"] = hash_label
    return k.V1PodTemplateSpec(
        metadata=k.V1ObjectMeta(labels=labels),
        spec=k.V1PodSpec(node_selector=node_selector, containers=[k.V1Container(name="app", image=image)]))


def _deployment(rev="2", **tpl):
    return k.V1Deployment(
        metadata=k.V1ObjectMeta(name="web", namespace="demo", uid="dep-uid", annotations={write.REVISION: rev}),
        spec=k.V1DeploymentSpec(selector=k.V1LabelSelector(match_labels={"app": "web"}), template=_template(**tpl)))


@pytest.fixture
def api(monkeypatch):
    apps, core = MagicMock(), MagicMock()
    monkeypatch.setattr(write.kube, "_apps", apps)
    monkeypatch.setattr(write.kube, "_core", core)
    monkeypatch.setattr(write.kube, "_loaded", True)
    return apps, core


# ---------------------------------------------------------------- bước 1-3: chặn trước khi gọi API

def test_unknown_tool_blocked(api):
    r = execute_write("delete_namespace", {"namespace": "demo"})
    assert r.status == "blocked" and "allowed" in r.message


def test_schema_rejects_fields_outside_whitelist(api):
    apps, _ = api
    r = execute_write("patch_pod_template", {"namespace": "demo", "deployment": "web",
                      "patch": {"containers": {"app": {"securityContext": {"privileged": True}}}}})
    assert r.status == "blocked" and "securityContext" in r.message
    apps.read_namespaced_deployment.assert_not_called()


def test_guard_blocks_before_any_api_call(api):
    apps, _ = api
    r = execute_write("rollout_restart", {"namespace": "kube-system", "deployment": "coredns"})
    assert r.status == "blocked" and r.message.startswith("Blocked by guardrail")
    apps.read_namespaced_deployment.assert_not_called()
    apps.patch_namespaced_deployment.assert_not_called()


# ---------------------------------------------------------------- bước 4-5: dry-run rồi mới làm thật

def test_patch_runs_dry_run_then_real_with_strategic_merge(api):
    apps, _ = api
    apps.read_namespaced_deployment.return_value = _deployment()
    apps.patch_namespaced_deployment.return_value = _deployment(image="nginx:1.27")
    r = execute_write("patch_pod_template", {"namespace": "demo", "deployment": "web",
                      "patch": {"containers": {"app": {"image": "nginx:1.27"}}}})
    assert r.status == "applied"
    calls = apps.patch_namespaced_deployment.call_args_list
    assert [c.kwargs["dry_run"] for c in calls] == ["All", None]          # dry-run trước, thật sau
    assert all(c.kwargs["_content_type"] == SMP for c in calls)
    body = calls[0].args[2]
    assert body == {"spec": {"template": {"spec": {"containers": [{"name": "app", "image": "nginx:1.27"}]}}}}
    assert "-  - image: nginx:1.27-notreal" in r.diff and "+  - image: nginx:1.27" in r.diff
    assert r.rollback == {"tool": "rollout_undo",
                          "args": {"namespace": "demo", "deployment": "web", "to_revision": 2}}


def test_preview_stops_after_dry_run(api):
    apps, _ = api
    apps.read_namespaced_deployment.return_value = _deployment(node_selector={"disktype": "ssd"})
    apps.patch_namespaced_deployment.return_value = _deployment()
    r = execute_write("patch_pod_template", {"namespace": "demo", "deployment": "web",
                      "patch": {"clearNodeSelector": True}}, preview_only=True)
    assert r.status == "previewed" and "disktype: ssd" in r.diff
    assert apps.patch_namespaced_deployment.call_count == 1
    assert apps.patch_namespaced_deployment.call_args.args[2] == {"spec": {"template": {"spec": {"nodeSelector": None}}}}


def test_dry_run_rejection_means_nothing_applied(api):
    apps, _ = api
    apps.read_namespaced_deployment.return_value = _deployment()
    err = ApiException(status=422, reason="Unprocessable Entity")
    err.body = '{"message": "spec.template.spec.containers[0].image: Required value"}'
    apps.patch_namespaced_deployment.side_effect = err
    r = execute_write("patch_pod_template", {"namespace": "demo", "deployment": "web",
                      "patch": {"containers": {"app": {"image": "nginx:1.27"}}}})
    assert r.status == "failed" and r.message.startswith("dry-run rejected")
    assert apps.patch_namespaced_deployment.call_count == 1                # không có lần gọi thật


def test_unknown_container_is_blocked(api):
    apps, _ = api
    apps.read_namespaced_deployment.return_value = _deployment()
    r = execute_write("patch_pod_template", {"namespace": "demo", "deployment": "web",
                      "patch": {"containers": {"sidecar": {"image": "busybox:1.36"}}}})
    assert r.status == "blocked" and "sidecar" in r.message
    apps.patch_namespaced_deployment.assert_not_called()


def test_noop_patch_is_blocked(api):
    apps, _ = api
    apps.read_namespaced_deployment.return_value = _deployment(image="nginx:1.27")
    apps.patch_namespaced_deployment.return_value = _deployment(image="nginx:1.27")
    r = execute_write("patch_pod_template", {"namespace": "demo", "deployment": "web",
                      "patch": {"containers": {"app": {"image": "nginx:1.27"}}}})
    assert r.status == "blocked" and "changes nothing" in r.message


def test_probe_is_replaced_whole(api):
    body = write._template_patch_body(write.TemplatePatch.model_validate(
        {"containers": {"app": {"livenessProbe": {"tcpSocket": {"port": 80}}}}}))
    probe = body["spec"]["template"]["spec"]["containers"][0]["livenessProbe"]
    assert probe == {"tcpSocket": {"port": 80}, "$patch": "replace"}


# ---------------------------------------------------------------- rollout_undo

def _rs(rev, image, uid="dep-uid"):
    return k.V1ReplicaSet(
        metadata=k.V1ObjectMeta(name=f"web-{rev}", annotations={write.REVISION: str(rev)},
                                owner_references=[k.V1OwnerReference(api_version="apps/v1", kind="Deployment",
                                                                     name="web", uid=uid)]),
        spec=k.V1ReplicaSetSpec(selector=k.V1LabelSelector(match_labels={"app": "web"}),
                                template=_template(image=image, hash_label=f"h{rev}")))


def test_rollout_undo_goes_to_previous_revision(api):
    apps, _ = api
    apps.read_namespaced_deployment.return_value = _deployment(rev="3", image="nginx:1.27-notreal")
    apps.list_namespaced_replica_set.return_value = k.V1ReplicaSetList(items=[
        _rs(1, "nginx:1.25"), _rs(2, "nginx:1.27"), _rs(3, "nginx:1.27-notreal"),
        _rs(9, "evil:1", uid="other")])                                   # RS của deployment khác: bỏ qua
    apps.patch_namespaced_deployment.return_value = _deployment(rev="4", image="nginx:1.27")
    r = execute_write("rollout_undo", {"namespace": "demo", "deployment": "web"})
    assert r.status == "applied" and "from revision 3 to 2" in r.message
    call = apps.patch_namespaced_deployment.call_args
    assert call.kwargs["_content_type"] == JSON_PATCH
    op = call.args[2][0]
    assert op["op"] == "replace" and op["path"] == "/spec/template"
    assert op["value"]["spec"]["containers"][0]["image"] == "nginx:1.27"
    assert "pod-template-hash" not in op["value"]["metadata"]["labels"]
    assert r.rollback["args"]["to_revision"] == 3


def test_rollout_undo_without_history_is_blocked(api):
    apps, _ = api
    apps.read_namespaced_deployment.return_value = _deployment(rev="1")
    apps.list_namespaced_replica_set.return_value = k.V1ReplicaSetList(items=[_rs(1, "nginx:1.27-notreal")])
    r = execute_write("rollout_undo", {"namespace": "demo", "deployment": "web"})
    assert r.status == "blocked" and "no revision" in r.message
    apps.patch_namespaced_deployment.assert_not_called()


# ---------------------------------------------------------------- configmap + hoàn tác

def test_create_configmap_labels_it_and_undo_deletes_only_ours(api):
    _, core = api
    r = execute_write("create_configmap", {"namespace": "demo", "name": "app-config", "data": {"mode": "prod"}})
    assert r.status == "applied" and "+   mode: prod" in r.diff
    created = core.create_namespaced_config_map.call_args_list
    assert [c.kwargs["dry_run"] for c in created] == ["All", None]
    assert created[1].args[1].metadata.labels == {"created-by": "ai-sre-agent"}

    core.read_namespaced_config_map.return_value = k.V1ConfigMap(
        metadata=k.V1ObjectMeta(name="app-config", labels={"created-by": "ai-sre-agent"}))
    assert undo(r).status == "applied"
    core.delete_namespaced_config_map.assert_called_once_with("app-config", "demo")


def test_undo_refuses_configmap_not_created_by_agent(api):
    _, core = api
    core.read_namespaced_config_map.return_value = k.V1ConfigMap(metadata=k.V1ObjectMeta(name="app-config"))
    fake = write.WriteResult("applied", "create_configmap", "x",
                             rollback={"tool": "delete_configmap", "args": {"namespace": "demo", "name": "app-config"}})
    assert undo(fake).status == "blocked"
    core.delete_namespaced_config_map.assert_not_called()


def test_existing_configmap_conflict_is_failed(api):
    _, core = api
    core.create_namespaced_config_map.side_effect = ApiException(status=409, reason="Conflict")
    r = execute_write("create_configmap", {"namespace": "demo", "name": "app-config", "data": {"mode": "x"}})
    assert r.status == "failed" and "409" in r.message


# ---------------------------------------------------------------- schema cho LLM

def test_four_write_tools_and_calling_them_goes_through_guards(api):
    assert [t.name for t in WRITE_TOOLS] == ["rollout_undo", "patch_pod_template", "rollout_restart", "create_configmap"]
    out = write.rollout_restart.invoke({"namespace": "kube-system", "deployment": "coredns"})
    assert out.startswith("[blocked]")
    from langchain_core.utils.function_calling import convert_to_openai_tool
    schema = str(convert_to_openai_tool(write.patch_pod_template))    # đúng thứ LLM nhận được
    assert "containers" in schema and "livenessProbe" in schema and "securityContext" not in schema
