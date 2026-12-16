"""Tool ghi: thay đổi cluster để sửa lỗi. LLM KHÔNG gọi trực tiếp các tool này.

Luồng: LLM chỉ ĐỀ XUẤT (tool_name, tool_args) → preview (dry-run, ra diff) → người duyệt → execute.
Mọi đường ghi đều đi qua execute_write(), gồm 5 bước, bước nào hỏng thì dừng ở đó:
1. Tên tool có trong danh sách trắng (4 tool)            → không: blocked
2. Tham số đúng schema Pydantic (extra="forbid")          → không: blocked
3. guards.check(): luật cứng về giá trị                   → không: blocked
4. Dry-run trên API server (kiểm tra thật, không lưu)      → lỗi:   failed
5. Áp dụng thật (bỏ qua nếu chỉ preview)                   → lỗi:   failed;  được: applied
Kết quả luôn là một WriteResult, không bao giờ ném exception. Cách hoàn tác (rollback) do CODE
ghi lại từ trạng thái trước khi sửa, không do LLM viết.

4 tool, tất cả chỉ ghi trong một namespace (nên agent chỉ cần Role, không cần ClusterRole):
  rollout_undo         quay Deployment về revision trước
  patch_pod_template   sửa vài trường được phép của pod template (image, resources, env, probe, ...)
  rollout_restart      khởi động lại pod của Deployment
  create_configmap     tạo ConfigMap mới (không ghi đè cái đã có)
"""
from __future__ import annotations

import difflib
import logging
from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Callable, Literal, Optional, Union

import yaml
from kubernetes import client
from langchain_core.tools import tool
from pydantic import BaseModel, ConfigDict, Field, ValidationError

from . import guards
from .kube import friendly_error, kube

log = logging.getLogger(__name__)

FIELD_MANAGER = "ai-sre-agent"                       # hiện trong managedFields: ai đã sửa trường nào
AGENT_LABEL = {"created-by": "ai-sre-agent"}         # đánh dấu thứ agent tạo ra, để chỉ được xoá đúng những thứ đó
REVISION = "deployment.kubernetes.io/revision"
SMP = "application/strategic-merge-patch+json"       # gộp theo khoá: container theo name, env theo name
JSON_PATCH = "application/json-patch+json"           # thay nguyên một đường dẫn (dùng cho rollout_undo)
MAX_DIFF_LINES = 80

_serialize = client.ApiClient().sanitize_for_serialization   # object Kubernetes → dict thuần


# ============================================================================= 1. SCHEMA (hình dạng tham số)
# extra="forbid": trường nào không khai báo ở đây thì bị từ chối. Danh sách trắng CHÍNH LÀ schema.
# Muốn agent sửa được thêm trường nào thì thêm vào đây (và thêm luật trong guards.py).

class _Strict(BaseModel):
    model_config = ConfigDict(extra="forbid")


class ResourceValues(_Strict):
    cpu: Optional[str] = Field(None, description='e.g. "250m", "1"')
    memory: Optional[str] = Field(None, description='e.g. "128Mi", "1Gi"')


class Resources(_Strict):
    limits: Optional[ResourceValues] = None
    requests: Optional[ResourceValues] = None


class EnvVar(_Strict):
    name: str
    value: str = Field(description="Literal value. References to Secrets are not allowed.")


class HTTPGet(_Strict):
    path: str = "/"
    port: Union[int, str]


class TCPSocket(_Strict):
    port: Union[int, str]


class Probe(_Strict):
    httpGet: Optional[HTTPGet] = None
    tcpSocket: Optional[TCPSocket] = None
    initialDelaySeconds: Optional[int] = None
    periodSeconds: Optional[int] = None
    timeoutSeconds: Optional[int] = None
    failureThreshold: Optional[int] = None


class ContainerPatch(_Strict):
    image: Optional[str] = None
    resources: Optional[Resources] = None
    env: Optional[list[EnvVar]] = Field(None, description="Merged by name with existing env vars.")
    command: Optional[list[str]] = None
    args: Optional[list[str]] = None
    livenessProbe: Optional[Probe] = Field(None, description="Replaces the whole probe.")
    readinessProbe: Optional[Probe] = Field(None, description="Replaces the whole probe.")
    startupProbe: Optional[Probe] = Field(None, description="Replaces the whole probe.")


class Toleration(_Strict):
    key: Optional[str] = None
    operator: Literal["Equal", "Exists"] = "Equal"
    value: Optional[str] = None
    effect: Optional[Literal["NoSchedule", "PreferNoSchedule", "NoExecute"]] = None


class TemplatePatch(_Strict):
    containers: dict[str, ContainerPatch] = Field(
        default_factory=dict, description="Changes per existing container, keyed by container name.")
    nodeSelector: Optional[dict[str, Optional[str]]] = Field(
        None, description="Keys to set; a null value removes that key.")
    clearNodeSelector: bool = Field(False, description="Remove the whole nodeSelector.")
    tolerations: Optional[list[Toleration]] = Field(None, description="Replaces the whole toleration list.")


class PatchPodTemplateArgs(_Strict):
    namespace: str
    deployment: str
    patch: TemplatePatch


class RolloutUndoArgs(_Strict):
    namespace: str
    deployment: str
    to_revision: Optional[int] = Field(None, description="Revision to return to; default is the previous one.")


class RolloutRestartArgs(_Strict):
    namespace: str
    deployment: str


class CreateConfigMapArgs(_Strict):
    namespace: str
    name: str
    data: dict[str, str]


# ============================================================================= 2. KẾT QUẢ

Status = Literal["previewed", "applied", "blocked", "failed"]


@dataclass
class WriteResult:
    """Kết quả cho CODE đọc (graph rẽ nhánh, eval đếm), không phải text cho LLM."""
    status: Status
    tool: str
    message: str
    diff: str = ""
    rollback: Optional[dict] = None          # {"tool": ..., "args": {...}} để hoàn tác, do code ghi lại

    @property
    def ok(self) -> bool:
        return self.status in ("previewed", "applied")

    def as_text(self) -> str:
        parts = [f"[{self.status}] {self.tool}: {self.message}"]
        if self.diff:
            parts.append(self.diff)
        if self.rollback:
            parts.append(f"rollback: {self.rollback['tool']}({self.rollback['args']})")
        return "\n".join(parts)


@dataclass
class _Outcome:
    message: str
    diff: str = ""
    rollback: Optional[dict] = None


class Precondition(Exception):
    """Trạng thái cluster không cho phép làm việc này (container không tồn tại, không có revision trước...)."""


# ============================================================================= 3. BỘ ĐIỀU PHỐI

@dataclass
class _Spec:
    model: type[BaseModel]
    impl: Callable[[BaseModel, bool], _Outcome]      # impl(args, dry_run) → _Outcome


_REGISTRY: dict[str, _Spec] = {}       # điền ở cuối file


def execute_write(tool_name: str, args: dict, *, preview_only: bool = False) -> WriteResult:
    """Cửa duy nhất để ghi vào cluster. preview_only=True: dừng sau dry-run, trả diff cho người duyệt."""
    # 1. danh sách trắng tool
    spec = _REGISTRY.get(tool_name)
    if spec is None:
        return WriteResult("blocked", tool_name,
                           f"unknown write tool; allowed: {', '.join(sorted(_REGISTRY))}")
    # 2. schema
    try:
        parsed = spec.model.model_validate(args)
    except ValidationError as exc:
        errs = "; ".join(f"{'.'.join(str(x) for x in e['loc'])}: {e['msg']}" for e in exc.errors()[:5])
        return WriteResult("blocked", tool_name, f"invalid arguments: {errs}")
    # 3. luật cứng
    verdict = guards.check(tool_name, parsed)
    if not verdict.ok:
        log.warning("guard blocked %s: %s", tool_name, verdict.reason)
        return WriteResult("blocked", tool_name, f"Blocked by guardrail: {verdict.reason}")
    # 4. dry-run
    try:
        preview = spec.impl(parsed, True)
    except Precondition as exc:
        return WriteResult("blocked", tool_name, str(exc))
    except Exception as exc:  # noqa: BLE001
        return WriteResult("failed", tool_name, f"dry-run rejected: {friendly_error(exc)}")
    if preview_only:
        return WriteResult("previewed", tool_name, preview.message, preview.diff, preview.rollback)
    # 5. làm thật (chạy lại impl: cluster có thể đã đổi trong lúc chờ người duyệt)
    try:
        done = spec.impl(parsed, False)
    except Precondition as exc:
        return WriteResult("blocked", tool_name, str(exc))
    except Exception as exc:  # noqa: BLE001
        return WriteResult("failed", tool_name, f"apply failed: {friendly_error(exc)}")
    log.info("applied %s %s", tool_name, parsed.model_dump(exclude_none=True))
    return WriteResult("applied", tool_name, done.message, done.diff, done.rollback)


def undo(result: WriteResult) -> WriteResult:
    """Hoàn tác một lần ghi đã applied, dùng cách hoàn tác mà code đã ghi lại lúc đó."""
    if result.status != "applied" or not result.rollback:
        return WriteResult("blocked", "undo", f"nothing to undo for {result.tool} ({result.status})")
    tool_name, args = result.rollback["tool"], result.rollback["args"]
    if tool_name == "delete_configmap":
        return _delete_agent_configmap(args["namespace"], args["name"])
    return execute_write(tool_name, args)          # rollout_undo: đi qua đủ 5 bước như mọi lần ghi khác


# ============================================================================= 4. TỪNG TOOL (phần làm việc)

def _dry(dry_run: bool) -> Optional[str]:
    return "All" if dry_run else None


def _diff(before, after) -> str:
    """So hai pod template (hoặc object) dạng YAML, chỉ giữ dòng thay đổi và vài dòng ngữ cảnh."""
    a = yaml.safe_dump(_serialize(before), sort_keys=True).splitlines()
    b = yaml.safe_dump(_serialize(after), sort_keys=True).splitlines()
    lines = list(difflib.unified_diff(a, b, "before", "after", n=2, lineterm=""))
    if len(lines) > MAX_DIFF_LINES:
        lines = lines[:MAX_DIFF_LINES] + [f"... ({len(lines) - MAX_DIFF_LINES} more diff lines)"]
    return "\n".join(lines)


def _revision(dep) -> Optional[int]:
    raw = (dep.metadata.annotations or {}).get(REVISION)
    return int(raw) if raw and raw.isdigit() else None


def _template_patch_body(p: TemplatePatch) -> dict:
    """Đổi TemplatePatch (dạng dễ cho LLM) thành strategic merge patch của Kubernetes."""
    spec: dict = {}
    if p.containers:
        containers = []
        for name, c in p.containers.items():
            body = {"name": name, **c.model_dump(exclude_none=True)}
            for probe in ("livenessProbe", "readinessProbe", "startupProbe"):
                if probe in body:
                    body[probe]["$patch"] = "replace"    # thay nguyên probe, không trộn httpGet cũ với tcpSocket mới
            containers.append(body)
        spec["containers"] = containers
    if p.clearNodeSelector:
        spec["nodeSelector"] = None                      # null trong merge patch = xoá trường
    elif p.nodeSelector is not None:
        spec["nodeSelector"] = p.nodeSelector            # {"disktype": None} = xoá riêng key đó
    if p.tolerations is not None:
        spec["tolerations"] = [t.model_dump(exclude_none=True) for t in p.tolerations]
    return {"spec": {"template": {"spec": spec}}}


def _patch_pod_template(a: PatchPodTemplateArgs, dry_run: bool) -> _Outcome:
    dep = kube.apps.read_namespaced_deployment(a.deployment, a.namespace)
    existing = {c.name for c in dep.spec.template.spec.containers}
    unknown = set(a.patch.containers) - existing
    if unknown:   # strategic merge sẽ THÊM container mới nếu sai tên → chặn trước
        raise Precondition(f"container(s) {sorted(unknown)} not in {a.deployment}; existing: {sorted(existing)}")
    rev = _revision(dep)
    out = kube.apps.patch_namespaced_deployment(
        a.deployment, a.namespace, _template_patch_body(a.patch),
        dry_run=_dry(dry_run), field_manager=FIELD_MANAGER, _content_type=SMP)
    diff = _diff(dep.spec.template, out.spec.template)
    if not diff:
        raise Precondition("patch changes nothing in the pod template")
    rollback = ({"tool": "rollout_undo",
                 "args": {"namespace": a.namespace, "deployment": a.deployment, "to_revision": rev}}
                if rev else None)
    return _Outcome(f"pod template of {a.namespace}/{a.deployment} {'would be ' if dry_run else ''}patched",
                    diff, rollback)


def _rollout_undo(a: RolloutUndoArgs, dry_run: bool) -> _Outcome:
    """Làm giống kubectl rollout undo: lấy pod template của ReplicaSet ứng với revision đích, ghi vào Deployment."""
    dep = kube.apps.read_namespaced_deployment(a.deployment, a.namespace)
    current = _revision(dep)
    selector = ",".join(f"{k}={v}" for k, v in (dep.spec.selector.match_labels or {}).items())
    replica_sets = kube.apps.list_namespaced_replica_set(a.namespace, label_selector=selector).items
    by_rev = {}
    for rs in replica_sets:
        owned = any(o.uid == dep.metadata.uid for o in (rs.metadata.owner_references or []))
        rev = _revision(rs)
        if owned and rev is not None:
            by_rev[rev] = rs
    target = a.to_revision or max((r for r in by_rev if current is None or r < current), default=None)
    if target is None or target not in by_rev:
        raise Precondition(f"no revision to return to (current={current}, known={sorted(by_rev)})")
    if target == current:
        raise Precondition(f"revision {target} is already the current one")

    template = _serialize(by_rev[target].spec.template)
    template.get("metadata", {}).get("labels", {}).pop("pod-template-hash", None)   # nhãn riêng của ReplicaSet
    body = [{"op": "replace", "path": "/spec/template", "value": template}]
    out = kube.apps.patch_namespaced_deployment(
        a.deployment, a.namespace, body,
        dry_run=_dry(dry_run), field_manager=FIELD_MANAGER, _content_type=JSON_PATCH)
    rollback = ({"tool": "rollout_undo",
                 "args": {"namespace": a.namespace, "deployment": a.deployment, "to_revision": current}}
                if current else None)
    verb = "would roll back" if dry_run else "rolled back"
    return _Outcome(f"{a.namespace}/{a.deployment} {verb} from revision {current} to {target}",
                    _diff(dep.spec.template, out.spec.template), rollback)


def _rollout_restart(a: RolloutRestartArgs, dry_run: bool) -> _Outcome:
    """Làm giống kubectl rollout restart: đổi một annotation trong template để Deployment tạo pod mới."""
    dep = kube.apps.read_namespaced_deployment(a.deployment, a.namespace)
    now = datetime.now(timezone.utc).isoformat(timespec="seconds")
    body = {"spec": {"template": {"metadata": {"annotations": {"kubectl.kubernetes.io/restartedAt": now}}}}}
    out = kube.apps.patch_namespaced_deployment(
        a.deployment, a.namespace, body,
        dry_run=_dry(dry_run), field_manager=FIELD_MANAGER, _content_type=SMP)
    verb = "would restart" if dry_run else "restarted"
    return _Outcome(f"{a.namespace}/{a.deployment} {verb}", _diff(dep.spec.template, out.spec.template), None)


def _create_configmap(a: CreateConfigMapArgs, dry_run: bool) -> _Outcome:
    body = client.V1ConfigMap(
        metadata=client.V1ObjectMeta(name=a.name, namespace=a.namespace, labels=dict(AGENT_LABEL)),
        data=a.data)
    # Đã tồn tại → API trả 409 Conflict ngay ở dry-run. Agent chỉ tạo mới, không ghi đè.
    kube.core.create_namespaced_config_map(a.namespace, body, dry_run=_dry(dry_run), field_manager=FIELD_MANAGER)
    diff = "\n".join([f"+ ConfigMap {a.namespace}/{a.name} (label created-by=ai-sre-agent)"]
                     + [f"+   {k}: {v}" for k, v in sorted(a.data.items())])
    rollback = {"tool": "delete_configmap", "args": {"namespace": a.namespace, "name": a.name}}
    verb = "would be created" if dry_run else "created"
    return _Outcome(f"ConfigMap {a.namespace}/{a.name} {verb}", diff, rollback)


def _delete_agent_configmap(namespace: str, name: str) -> WriteResult:
    """Chỉ dùng để hoàn tác: chỉ xoá ConfigMap do chính agent tạo (có nhãn created-by=ai-sre-agent)."""
    v = guards.check_namespace(namespace)
    if not v.ok:
        return WriteResult("blocked", "delete_configmap", f"Blocked by guardrail: {v.reason}")
    try:
        cm = kube.core.read_namespaced_config_map(name, namespace)
        labels = cm.metadata.labels or {}
        if any(labels.get(k) != val for k, val in AGENT_LABEL.items()):
            return WriteResult("blocked", "delete_configmap", f"{namespace}/{name} was not created by the agent")
        kube.core.delete_namespaced_config_map(name, namespace)
    except Exception as exc:  # noqa: BLE001
        return WriteResult("failed", "delete_configmap", friendly_error(exc))
    return WriteResult("applied", "delete_configmap", f"ConfigMap {namespace}/{name} deleted")


_REGISTRY.update({
    "patch_pod_template": _Spec(PatchPodTemplateArgs, _patch_pod_template),
    "rollout_undo": _Spec(RolloutUndoArgs, _rollout_undo),
    "rollout_restart": _Spec(RolloutRestartArgs, _rollout_restart),
    "create_configmap": _Spec(CreateConfigMapArgs, _create_configmap),
})


# ============================================================================= 5. MÔ TẢ CHO LLM
# Các @tool này để node propose biết có những hành động nào và tham số ra sao (schema + mô tả).
# Gọi chúng thì cũng đi qua execute_write: không có đường nào ghi mà bỏ qua guard.

@tool("rollout_undo", args_schema=RolloutUndoArgs)
def rollout_undo(namespace: str, deployment: str, to_revision: Optional[int] = None) -> str:
    """Roll a Deployment back to an earlier revision (like kubectl rollout undo).

    Best fix when a recent change broke a Deployment that worked before (bad image, bad command, bad config).
    """
    return execute_write("rollout_undo", {"namespace": namespace, "deployment": deployment,
                                          "to_revision": to_revision}).as_text()


@tool("patch_pod_template", args_schema=PatchPodTemplateArgs)
def patch_pod_template(namespace: str, deployment: str, patch: TemplatePatch) -> str:
    """Change allowed fields of a Deployment's pod template: per-container image, resources, env, command, args, probes; pod-level nodeSelector and tolerations.

    Use when the right value is known from evidence. Containers are addressed by their existing name.
    """
    p = patch.model_dump() if isinstance(patch, BaseModel) else patch
    return execute_write("patch_pod_template", {"namespace": namespace, "deployment": deployment,
                                                "patch": p}).as_text()


@tool("rollout_restart", args_schema=RolloutRestartArgs)
def rollout_restart(namespace: str, deployment: str) -> str:
    """Restart all pods of a Deployment (like kubectl rollout restart).

    Use after fixing something the pods depend on; restarting alone rarely fixes a crash.
    """
    return execute_write("rollout_restart", {"namespace": namespace, "deployment": deployment}).as_text()


@tool("create_configmap", args_schema=CreateConfigMapArgs)
def create_configmap(namespace: str, name: str, data: dict[str, str]) -> str:
    """Create a missing ConfigMap. Never overwrites an existing one.

    Values are usually guesses: say so in the proposal so a human can confirm them.
    """
    return execute_write("create_configmap", {"namespace": namespace, "name": name, "data": data}).as_text()


WRITE_TOOLS = [rollout_undo, patch_pod_template, rollout_restart, create_configmap]
