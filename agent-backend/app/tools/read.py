"""Tool đọc: cho LLM nhìn vào cluster, không thay đổi gì.

Mỗi tool có 2 phần:
- Hàm @tool (phần LLM thấy): tên, tham số, docstring → LangChain sinh JSON schema gửi cho LLM.
- Hàm fmt* (phần làm việc): gọi API qua kube, gom đúng các trường cần để chẩn đoán, in thành text gọn.

Mọi tool đi qua _safe(): lỗi API thành text "Error ...", kết quả dài thì bị cắt. Tool không bao giờ
ném exception ra ngoài, nên một lần gọi sai không làm sập vòng ReAct, LLM đọc lỗi và gọi lại cho đúng.
"""
from __future__ import annotations

from datetime import datetime, timezone
from typing import Callable, Optional

from langchain_core.tools import tool

from .kube import friendly_error, kube, qty_to_str, truncate

MAX_EVENTS = 30
LOG_TAIL_LINES = 60


def _safe(build: Callable[[], str]) -> str:
    """Chạy phần làm việc của tool; mọi lỗi thành một dòng text, mọi kết quả dài bị cắt."""
    try:
        return truncate(build())
    except Exception as exc:  # noqa: BLE001  - cố ý bắt hết: tool phải luôn trả text cho LLM
        return friendly_error(exc)


def _age(ts: Optional[datetime]) -> str:
    """'5m', '2h', '3d' — LLM cần biết sự kiện mới hay cũ, không cần timestamp đầy đủ."""
    if ts is None:
        return "?"
    seconds = int((datetime.now(timezone.utc) - ts).total_seconds())
    for unit, size in (("d", 86400), ("h", 3600), ("m", 60)):
        if seconds >= size:
            return f"{seconds // size}{unit}"
    return f"{max(seconds, 0)}s"


def _kv(d: Optional[dict]) -> str:
    return ", ".join(f"{k}={v}" for k, v in sorted((d or {}).items())) or "-"


def _container_state(state) -> str:
    """Rút gọn V1ContainerState thành một cụm từ: 'Running', 'Waiting: ImagePullBackOff (...)'."""
    if state is None:
        return "-"
    if state.running:
        return "Running"
    if state.waiting:
        msg = f" ({state.waiting.message})" if state.waiting.message else ""
        return f"Waiting: {state.waiting.reason}{msg}"
    if state.terminated:
        t = state.terminated
        return f"Terminated: {t.reason} exitCode={t.exit_code}"
    return "-"


# ----------------------------------------------------------------------------- phần làm việc

def _fmt_pods(namespace: str) -> str:
    pods = kube.core.list_namespaced_pod(namespace).items
    if not pods:
        return f"No pods in namespace {namespace}."
    lines = [f"Pods in {namespace} ({len(pods)}):", "NAME | PHASE | READY | RESTARTS | REASON | NODE"]
    for p in pods:
        statuses = p.status.container_statuses or []
        ready = sum(1 for s in statuses if s.ready)
        restarts = sum(s.restart_count or 0 for s in statuses)
        # Lý do "thật" thường nằm ở container đang Waiting, không nằm ở phase (phase chỉ là Pending/Running).
        reason = next((s.state.waiting.reason for s in statuses if s.state and s.state.waiting), "") or "-"
        lines.append(
            f"{p.metadata.name} | {p.status.phase} | {ready}/{len(p.spec.containers)} | "
            f"{restarts} | {reason} | {p.spec.node_name or '-'}"
        )
    return "\n".join(lines)


def _fmt_events(namespace: str, pod_name: str) -> str:
    events = kube.core.list_namespaced_event(
        namespace,
        field_selector=f"involvedObject.name={pod_name}",  # lọc ở server, không kéo hết events về
    ).items
    if not events:
        return f"No events for pod {pod_name} in {namespace} (events expire after ~1h)."

    def when(e):
        return e.last_timestamp or e.event_time or e.metadata.creation_timestamp or datetime.min.replace(tzinfo=timezone.utc)

    events = sorted(events, key=when, reverse=True)[:MAX_EVENTS]
    lines = [f"Events for pod {pod_name} (newest first):", "AGE | TYPE | REASON | COUNT | MESSAGE"]
    for e in events:
        lines.append(f"{_age(when(e))} | {e.type} | {e.reason} | x{e.count or 1} | {e.message}")
    return "\n".join(lines)


def _fmt_describe(namespace: str, pod_name: str) -> str:
    p = kube.core.read_namespaced_pod(pod_name, namespace)
    s, st = p.spec, p.status
    owner = ", ".join(f"{o.kind}/{o.name}" for o in (p.metadata.owner_references or [])) or "-"
    lines = [
        f"Pod {namespace}/{pod_name}",
        f"Owner: {owner}",
        f"Phase: {st.phase}   Node: {s.node_name or '-'}",
        f"NodeSelector: {_kv(s.node_selector)}",
        f"Affinity: {'set' if s.affinity else '-'}",
        "Tolerations: " + (", ".join(f"{t.key}:{t.effect}" for t in (s.tolerations or []) if t.key) or "-"),
    ]
    # Điều kiện False (vd PodScheduled=False, Unschedulable) chính là câu trả lời cho ca Pending.
    for c in st.conditions or []:
        if c.status != "True":
            lines.append(f"Condition {c.type}={c.status}: {c.reason or ''} {c.message or ''}".rstrip())

    statuses = {cs.name: cs for cs in (st.container_statuses or [])}
    for c in s.containers:
        cs = statuses.get(c.name)
        res = c.resources
        lines += [
            f"Container {c.name}:",
            f"  Image: {c.image}",
            f"  Requests: cpu={qty_to_str((res.requests or {}).get('cpu') if res else None)} "
            f"memory={qty_to_str((res.requests or {}).get('memory') if res else None)}",
            f"  Limits: cpu={qty_to_str((res.limits or {}).get('cpu') if res else None)} "
            f"memory={qty_to_str((res.limits or {}).get('memory') if res else None)}",
            f"  State: {_container_state(cs.state) if cs else '-'}",
            f"  Last state: {_container_state(cs.last_state) if cs else '-'}",   # OOMKilled nằm ở đây
            f"  Restarts: {cs.restart_count if cs else 0}",
        ]
        # ConfigMap/Secret mà container cần: thiếu cái nào là ra ca CreateContainerConfigError.
        refs = []
        for ef in c.env_from or []:
            if ef.config_map_ref:
                refs.append(f"configmap/{ef.config_map_ref.name}")
            if ef.secret_ref:
                refs.append(f"secret/{ef.secret_ref.name}")
        for ev in c.env or []:
            src = ev.value_from
            if src and src.config_map_key_ref:
                refs.append(f"configmap/{src.config_map_key_ref.name}")
            if src and src.secret_key_ref:
                refs.append(f"secret/{src.secret_key_ref.name}")
        if refs:
            lines.append("  Env from: " + ", ".join(sorted(set(refs))))

    vols = []
    for v in s.volumes or []:
        if v.config_map:
            vols.append(f"{v.name}->configmap/{v.config_map.name}")
        elif v.secret:
            vols.append(f"{v.name}->secret/{v.secret.secret_name}")
        elif v.persistent_volume_claim:
            vols.append(f"{v.name}->pvc/{v.persistent_volume_claim.claim_name}")
    if vols:
        lines.append("Volumes: " + ", ".join(vols))
    return "\n".join(lines)


def _fmt_logs(namespace: str, pod_name: str, previous: bool, container: Optional[str]) -> str:
    kwargs = {"tail_lines": LOG_TAIL_LINES, "previous": previous}
    if container:
        kwargs["container"] = container
    text = kube.core.read_namespaced_pod_log(pod_name, namespace, **kwargs)
    which = "previous (crashed) container" if previous else "current container"
    return f"Last {LOG_TAIL_LINES} log lines of {pod_name}, {which}:\n{text or '(empty)'}"


def _fmt_nodes() -> str:
    nodes = kube.core.list_node().items
    lines = [f"Nodes ({len(nodes)}):"]
    for n in nodes:
        ready = next((c.status for c in (n.status.conditions or []) if c.type == "Ready"), "Unknown")
        alloc = n.status.allocatable or {}
        taints = ", ".join(f"{t.key}={t.value or ''}:{t.effect}" for t in (n.spec.taints or [])) or "-"
        lines += [
            f"{n.metadata.name}: Ready={ready}  cpu={qty_to_str(alloc.get('cpu'))}  "
            f"memory={qty_to_str(alloc.get('memory'))}  unschedulable={bool(n.spec.unschedulable)}",
            f"  labels: {_kv(n.metadata.labels)}",
            f"  taints: {taints}",
        ]
    return "\n".join(lines)


def _fmt_deployment(namespace: str, name: str) -> str:
    d = kube.apps.read_namespaced_deployment(name, namespace)
    s, st, tpl = d.spec, d.status, d.spec.template.spec
    lines = [
        f"Deployment {namespace}/{name}",
        f"Replicas: desired={s.replicas} ready={st.ready_replicas or 0} "
        f"updated={st.updated_replicas or 0} available={st.available_replicas or 0}",
        f"Selector: {_kv(s.selector.match_labels)}",
        f"Template nodeSelector: {_kv(tpl.node_selector)}",
    ]
    for c in tpl.containers:
        res = c.resources
        lines.append(
            f"Container {c.name}: image={c.image} "
            f"limits={_kv(res.limits if res else None)} requests={_kv(res.requests if res else None)}"
        )
    for c in st.conditions or []:
        lines.append(f"Condition {c.type}={c.status}: {c.reason or ''} {c.message or ''}".rstrip())
    return "\n".join(lines)


def _fmt_namespace(namespace: str) -> str:
    core = kube.core
    cms = core.list_namespaced_config_map(namespace).items
    secrets = core.list_namespaced_secret(namespace).items
    svcs = core.list_namespaced_service(namespace).items
    pvcs = core.list_namespaced_persistent_volume_claim(namespace).items
    lines = [f"Resources in {namespace}:"]
    lines.append("ConfigMaps: " + (", ".join(
        f"{c.metadata.name}[{','.join(sorted((c.data or {}).keys()))}]" for c in cms) or "-"))
    # Secret: chỉ tên và type, KHÔNG BAO GIỜ đưa giá trị vào context của LLM.
    lines.append("Secrets: " + (", ".join(f"{x.metadata.name}({x.type})" for x in secrets) or "-"))
    lines.append("Services: " + (", ".join(
        f"{x.metadata.name}({x.spec.type}:{','.join(str(p.port) for p in (x.spec.ports or []))})" for x in svcs) or "-"))
    lines.append("PVCs: " + (", ".join(f"{x.metadata.name}({x.status.phase})" for x in pvcs) or "-"))
    return "\n".join(lines)


# ----------------------------------------------------------------------------- phần LLM thấy

@tool(parse_docstring=True)
def list_pods(namespace: str) -> str:
    """List pods in a namespace with phase, readiness, restarts and waiting reason.

    Use this first to find exact pod names; never guess a pod name.

    Args:
        namespace: Kubernetes namespace, e.g. "demo".
    """
    return _safe(lambda: _fmt_pods(namespace))


@tool(parse_docstring=True)
def get_pod_events(namespace: str, pod_name: str) -> str:
    """Get recent events for one pod, newest first.

    Events explain scheduling failures, image pull errors, OOM kills and probe failures.

    Args:
        namespace: Namespace of the pod.
        pod_name: Exact pod name from list_pods.
    """
    return _safe(lambda: _fmt_events(namespace, pod_name))


@tool(parse_docstring=True)
def describe_pod(namespace: str, pod_name: str) -> str:
    """Summarize a pod's spec and status: node, nodeSelector, tolerations, images, resources, container states and referenced ConfigMaps/Secrets.

    Use this to compare what the pod requires against what the cluster has.

    Args:
        namespace: Namespace of the pod.
        pod_name: Exact pod name from list_pods.
    """
    return _safe(lambda: _fmt_describe(namespace, pod_name))


@tool(parse_docstring=True)
def get_pod_logs(namespace: str, pod_name: str, previous: bool = False, container: Optional[str] = None) -> str:
    """Get the last 60 log lines of a pod's container.

    Use previous=True for a crashing container to read the logs of the run that crashed.

    Args:
        namespace: Namespace of the pod.
        pod_name: Exact pod name from list_pods.
        previous: Read logs of the previous (crashed) container instead of the current one.
        container: Container name; only needed when the pod has several containers.
    """
    return _safe(lambda: _fmt_logs(namespace, pod_name, previous, container))


@tool(parse_docstring=True)
def list_nodes() -> str:
    """List cluster nodes with Ready status, labels, taints and allocatable CPU/memory.

    Use this when a pod is Pending to check nodeSelector labels, taints and capacity.
    """
    return _safe(_fmt_nodes)


@tool(parse_docstring=True)
def get_deployment(namespace: str, name: str) -> str:
    """Summarize a Deployment: replica counts, selector, pod template (nodeSelector, images, resources) and conditions.

    Use this to find what to fix, since pods are recreated from the Deployment template.

    Args:
        namespace: Namespace of the deployment.
        name: Deployment name: the pod's Owner ReplicaSet (from describe_pod) without its last "-hash" part.
    """
    return _safe(lambda: _fmt_deployment(namespace, name))


@tool(parse_docstring=True)
def list_namespace_resources(namespace: str) -> str:
    """List ConfigMaps (with keys), Secrets (names only), Services and PVCs in a namespace.

    Use this to check whether a ConfigMap, Secret or PVC that a pod references exists.

    Args:
        namespace: Kubernetes namespace.
    """
    return _safe(lambda: _fmt_namespace(namespace))


READ_TOOLS = [
    list_pods,
    get_pod_events,
    describe_pod,
    get_pod_logs,
    list_nodes,
    get_deployment,
    list_namespace_resources,
]
