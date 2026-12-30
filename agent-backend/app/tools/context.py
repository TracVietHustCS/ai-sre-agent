"""Bounded read-only snapshot before routing. Never read Secret values or answers."""
from __future__ import annotations

import re

from .kube import kube

REQUEST_TIMEOUT = (3, 10)
MAX_CONTEXT = 24000


def _mentioned(name: str, query: str) -> bool:
    return bool(re.search(r"(?<![\w.-])" + re.escape(name) + r"(?![\w.-])", query))


def _selector(selector) -> str:
    parts = [f"{k}={v}" for k, v in (selector.match_labels or {}).items()]
    for expression in selector.match_expressions or []:
        key, op, values = expression.key, expression.operator, expression.values or []
        if op in ("In", "NotIn"):
            parts.append(f"{key} {'in' if op == 'In' else 'notin'} ({','.join(values)})")
        elif op == "Exists":
            parts.append(key)
        elif op == "DoesNotExist":
            parts.append(f"!{key}")
        else:
            raise ValueError("Unsupported deployment selector")
    if not parts:
        raise ValueError("Empty deployment selector")
    return ",".join(parts)


def collect_context(namespace: str, query: str, target_deployment: str | None = None) -> str:
    """Resolve an exact pod/deployment, or the sole pod. Ambiguity fails to Strong."""
    core = kube.core
    if not target_deployment:
        pods = core.list_namespaced_pod(namespace, _request_timeout=REQUEST_TIMEOUT).items
        named = [p for p in pods if _mentioned(p.metadata.name, query)]
        if len(named) == 1:
            pods = named
        elif len(named) > 1:
            raise ValueError("Multiple target pods; specify one workload")
        else:
            deployments = kube.apps.list_namespaced_deployment(namespace, _request_timeout=REQUEST_TIMEOUT).items
            named_deployments = [d.metadata.name for d in deployments if _mentioned(d.metadata.name, query)]
            if len(named_deployments) == 1:
                target_deployment = named_deployments[0]
            elif len(named_deployments) > 1 or len(pods) != 1:
                raise ValueError("Target workload is ambiguous or unavailable")
    if target_deployment:
        deployment = kube.apps.read_namespaced_deployment(
            target_deployment, namespace, _request_timeout=REQUEST_TIMEOUT
        )
        pods = core.list_namespaced_pod(
            namespace, label_selector=_selector(deployment.spec.selector), _request_timeout=REQUEST_TIMEOUT
        ).items
    pods = [p for p in pods if not p.metadata.deletion_timestamp]
    if not pods:
        raise ValueError("No active pod for target workload")
    # One incident per route. Prefer a non-ready pod when a deployment has replicas.
    pods.sort(key=lambda p: (any(c.type == "Ready" and c.status == "True" for c in p.status.conditions or []), p.metadata.name))
    pod = pods[0]
    name = pod.metadata.name
    lines = [f"Name: {name}", f"Namespace: {namespace}", f"Status: {pod.status.phase}",
             f"NodeSelector: {pod.spec.node_selector or {}}"]
    for condition in pod.status.conditions or []:
        if condition.status != "True":
            lines.append(f"{condition.type}: {condition.reason or ''} {condition.message or ''}")
    statuses = (pod.status.init_container_statuses or []) + (pod.status.container_statuses or [])
    for container in (pod.spec.init_containers or []) + pod.spec.containers:
        lines.append(f"Container: {container.name}\nImage: {container.image}")
    for status in statuses:
        lines.append(f"Container: {status.name}\nRestart Count: {status.restart_count}")
        for title, state in (("State", status.state), ("Last State", status.last_state)):
            if state:
                detail = state.waiting or state.terminated
                if detail:
                    lines.append(f"{title}:\n  Reason: {detail.reason}\n  Message: {detail.message or ''}")
        # Logs only for crashing/restarted containers; unavailable previous logs are optional.
        if status.restart_count or (status.state and status.state.terminated):
            try:
                logs = core.read_namespaced_pod_log(
                    name, namespace, container=status.name, previous=bool(status.restart_count),
                    tail_lines=50, limit_bytes=6000, _request_timeout=REQUEST_TIMEOUT,
                )
                lines.append(f"Logs ({status.name}):\n{logs}")
            except Exception:
                pass
    events = core.list_namespaced_event(
        namespace, field_selector=f"involvedObject.uid={pod.metadata.uid}",
        _request_timeout=REQUEST_TIMEOUT,
    ).items
    events.sort(key=lambda e: str(e.last_timestamp or e.event_time or e.metadata.creation_timestamp or ""), reverse=True)
    lines.append("Events:\n  Type Reason Message")
    lines.extend(f"  {e.type} {e.reason} {e.message}" for e in events[:30])
    return "\n".join(lines)[:MAX_CONTEXT]
