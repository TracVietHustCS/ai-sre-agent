"""Direct Kubernetes cluster integration for the Streamlit dashboard (DASHBOARD_MOCK=0).

Reads pods/namespaces via kubeconfig (or in-cluster config) and creates/cleans up
demo fault Deployments aligned with ``agent-backend/scripts/demo-faults.yaml``
using the label ``created-by: sre-dashboard``.
"""

from __future__ import annotations

import os
import random
import string
from datetime import datetime, timezone
from typing import Any

from kubernetes import client as k8s_client
from kubernetes import config as k8s_config
from kubernetes.client.exceptions import ApiException

from schemas import PodHealth, PodInfo, ScenarioInfo

DASHBOARD_LABEL_KEY = "created-by"
DASHBOARD_LABEL_VAL = "sre-dashboard"
DASHBOARD_SELECTOR = f"{DASHBOARD_LABEL_KEY}={DASHBOARD_LABEL_VAL}"

LIVE_SCENARIOS: list[ScenarioInfo] = [
    ScenarioInfo(
        key="nodeselector",
        label="Pending: nodeSelector không khớp node",
        category="SCHEDULING_CONSTRAINT",
        description="Pod yêu cầu node có label disktype=ssd không tồn tại trong cluster.",
    ),
    ScenarioInfo(
        key="oom",
        label="OOMKilled: vượt memory limit 48Mi",
        category="OOM_KILLED",
        description="Container đọc /dev/zero vượt limit 48Mi, bị kill với exit code 137.",
    ),
    ScenarioInfo(
        key="badimage",
        label="ImagePullBackOff: sai tag image",
        category="IMAGE_NOT_FOUND",
        description="Deployment dùng image nginx:1.27-notreal không tồn tại.",
    ),
    ScenarioInfo(
        key="missingcm",
        label="CreateContainerConfigError: thiếu ConfigMap",
        category="MISSING_CONFIG",
        description="Pod đọc biến môi trường từ ConfigMap app-config chưa tồn tại.",
    ),
    ScenarioInfo(
        key="crash",
        label="CrashLoopBackOff: app lỗi exit 1",
        category="APP_DEPENDENCY_FAILURE",
        description="Container in lỗi connection refused tới db:5432 rồi thoát với exit 1.",
    ),
    ScenarioInfo(
        key="healthy",
        label="Healthy: nginx chạy bình thường",
        category="HEALTHY",
        description="Deployment nginx:1.27 khoẻ mạnh để kiểm chứng trạng thái Running.",
    ),
]

_SYSTEM_NAMESPACES = {
    "kube-system",
    "kube-public",
    "kube-node-lease",
    "local-path-storage",
}

_ERROR_WAITING_REASONS = {
    "CrashLoopBackOff",
    "ImagePullBackOff",
    "ErrImagePull",
    "CreateContainerConfigError",
    "CreateContainerError",
    "InvalidImageName",
    "RunContainerError",
}


def _rand_suffix(length: int = 4) -> str:
    return "".join(random.choices(string.ascii_lowercase + string.digits, k=length))


def _format_age(ts: datetime | None) -> str:
    if ts is None:
        return "-"
    now = datetime.now(timezone.utc)
    if ts.tzinfo is None:
        ts = ts.replace(tzinfo=timezone.utc)
    secs = max(1, int((now - ts).total_seconds()))
    if secs < 60:
        return f"{secs}s"
    mins = secs // 60
    if mins < 60:
        return f"{mins}m"
    hours = mins // 60
    if hours < 24:
        return f"{hours}h"
    return f"{hours // 24}d"


def _classify_pod(pod: Any) -> tuple[str, PodHealth]:
    """Return human-readable status text and normalized health bucket."""
    if pod.metadata and pod.metadata.deletion_timestamp is not None:
        return "Terminating", "pending"

    status = pod.status
    phase = (status.phase or "Unknown") if status else "Unknown"
    c_statuses = (status.container_statuses or []) if status else []

    # Check container waiting / terminated error states first
    for cs in c_statuses:
        state = cs.state
        last_state = cs.last_state
        if state and state.waiting and state.waiting.reason:
            reason = state.waiting.reason
            if reason in _ERROR_WAITING_REASONS:
                last_reason = (
                    last_state.terminated.reason
                    if last_state and last_state.terminated
                    else None
                )
                if last_reason and last_reason != reason:
                    return f"{reason} · {last_reason}", "error"
                return reason, "error"
            if reason == "ContainerCreating":
                return "ContainerCreating", "pending"
        if state and state.terminated and state.terminated.exit_code not in (None, 0):
            reason = state.terminated.reason or f"ExitCode {state.terminated.exit_code}"
            return reason, "error"

    # Check scheduling failures (e.g. nodeSelector mismatch -> Unschedulable)
    conditions = (status.conditions or []) if status else []
    for cond in conditions:
        if cond.type == "PodScheduled" and cond.status == "False":
            reason = cond.reason or "Unschedulable"
            return reason, "error"

    if phase == "Running":
        all_ready = bool(c_statuses) and all(cs.ready for cs in c_statuses)
        return ("Running", "running") if all_ready else ("Running (NotReady)", "pending")
    if phase == "Pending":
        return "Pending", "pending"
    if phase == "Succeeded":
        return "Completed", "running"
    return phase, "error"


def _build_deployment_manifest(
    name: str,
    namespace: str,
    scenario_key: str,
) -> dict[str, Any]:
    """Build a Deployment dict matching agent-backend/scripts/demo-faults.yaml.

    Uses a neutral name (``svc-xxxx``) so the pod name never leaks the root cause
    to the LLM during diagnosis.
    """
    labels = {DASHBOARD_LABEL_KEY: DASHBOARD_LABEL_VAL, "app": name}

    if scenario_key == "nodeselector":
        pod_spec: dict[str, Any] = {
            "nodeSelector": {"disktype": "ssd"},
            "containers": [
                {
                    "name": "app",
                    "image": "nginx:1.27",
                    "resources": {
                        "requests": {"cpu": "10m", "memory": "16Mi"},
                        "limits": {"memory": "128Mi"},
                    },
                }
            ],
        }
    elif scenario_key == "badimage":
        pod_spec = {
            "containers": [
                {
                    "name": "app",
                    "image": "nginx:1.27-notreal",
                    "resources": {
                        "requests": {"cpu": "10m", "memory": "16Mi"},
                        "limits": {"memory": "128Mi"},
                    },
                }
            ],
        }
    elif scenario_key == "missingcm":
        pod_spec = {
            "containers": [
                {
                    "name": "app",
                    "image": "busybox:1.36",
                    "command": ["sh", "-c", "sleep 3600"],
                    "env": [
                        {
                            "name": "APP_MODE",
                            "valueFrom": {
                                "configMapKeyRef": {"name": "app-config", "key": "mode"}
                            },
                        }
                    ],
                    "resources": {
                        "requests": {"cpu": "10m", "memory": "16Mi"},
                        "limits": {"memory": "128Mi"},
                    },
                }
            ],
        }
    elif scenario_key == "crash":
        pod_spec = {
            "containers": [
                {
                    "name": "app",
                    "image": "busybox:1.36",
                    "command": [
                        "sh",
                        "-c",
                        "echo 'connecting to database at db:5432...'; sleep 2; "
                        "echo 'error: connection refused' >&2; exit 1",
                    ],
                    "resources": {
                        "requests": {"cpu": "10m", "memory": "16Mi"},
                        "limits": {"memory": "128Mi"},
                    },
                }
            ],
        }
    elif scenario_key == "oom":
        pod_spec = {
            "containers": [
                {
                    "name": "app",
                    "image": "busybox:1.36",
                    "command": ["sh", "-c", "tail /dev/zero"],
                    "resources": {
                        "requests": {"cpu": "10m", "memory": "16Mi"},
                        "limits": {"memory": "48Mi"},
                    },
                }
            ],
        }
    else:  # healthy
        pod_spec = {
            "containers": [
                {
                    "name": "app",
                    "image": "nginx:1.27",
                    "resources": {
                        "requests": {"cpu": "10m", "memory": "16Mi"},
                        "limits": {"memory": "128Mi"},
                    },
                }
            ],
        }

    return {
        "apiVersion": "apps/v1",
        "kind": "Deployment",
        "metadata": {"name": name, "namespace": namespace, "labels": labels},
        "spec": {
            "replicas": 1,
            "selector": {"matchLabels": {"app": name}},
            "template": {
                "metadata": {"labels": labels},
                "spec": pod_spec,
            },
        },
    }


class KubeCluster:
    """Thin Kubernetes API wrapper for reading pods and managing demo faults."""

    def __init__(self) -> None:
        self._load_config()
        self.core_v1 = k8s_client.CoreV1Api()
        self.apps_v1 = k8s_client.AppsV1Api()

    @staticmethod
    def _load_config() -> None:
        try:
            k8s_config.load_incluster_config()
        except k8s_config.ConfigException:
            kubeconfig = os.getenv("KUBECONFIG")
            k8s_config.load_kube_config(config_file=kubeconfig or None)

    def list_namespaces(self) -> list[str]:
        res = self.core_v1.list_namespace()
        names = [
            ns.metadata.name
            for ns in res.items
            if ns.metadata and ns.metadata.name not in _SYSTEM_NAMESPACES
        ]
        if "demo" in names:
            names.remove("demo")
            names.insert(0, "demo")
        return names or ["demo", "default"]

    def list_scenarios(self) -> list[ScenarioInfo]:
        return list(LIVE_SCENARIOS)

    def list_pods(self, namespace: str) -> list[PodInfo]:
        res = self.core_v1.list_namespaced_pod(namespace=namespace)
        pods: list[PodInfo] = []
        for p in res.items:
            status_text, health = _classify_pod(p)
            c_statuses = (p.status.container_statuses or []) if p.status else []
            spec_containers = (p.spec.containers or []) if p.spec else []
            total = len(c_statuses) or len(spec_containers) or 1
            ready_cnt = sum(1 for cs in c_statuses if cs.ready)
            restarts = sum(cs.restart_count or 0 for cs in c_statuses)

            pods.append(
                PodInfo(
                    name=p.metadata.name,
                    namespace=namespace,
                    status=status_text,
                    health=health,
                    ready=f"{ready_cnt}/{total}",
                    restarts=restarts,
                    age=_format_age(p.metadata.creation_timestamp),
                )
            )

        order = {"error": 0, "pending": 1, "running": 2}
        pods.sort(key=lambda item: (order.get(item.health, 3), item.name))
        return pods

    def _ensure_namespace(self, namespace: str) -> None:
        try:
            self.core_v1.read_namespace(name=namespace)
        except ApiException as exc:
            if exc.status == 404:
                self.core_v1.create_namespace(
                    body={"apiVersion": "v1", "kind": "Namespace", "metadata": {"name": namespace}}
                )
            else:
                raise

    def inject_fault(self, namespace: str, scenario_key: str) -> PodInfo:
        self._ensure_namespace(namespace)
        deploy_name = f"svc-{_rand_suffix(4)}"
        manifest = _build_deployment_manifest(deploy_name, namespace, scenario_key)
        self.apps_v1.create_namespaced_deployment(namespace=namespace, body=manifest)
        return PodInfo(
            name=deploy_name,
            namespace=namespace,
            status="Pending",
            health="pending",
            ready="0/1",
            restarts=0,
            age="1s",
            scenario_key=scenario_key,
        )

    def cleanup_namespace(self, namespace: str) -> int:
        deploys = self.apps_v1.list_namespaced_deployment(
            namespace=namespace,
            label_selector=DASHBOARD_SELECTOR,
        )
        removed = 0
        for dep in deploys.items:
            self.apps_v1.delete_namespaced_deployment(
                name=dep.metadata.name,
                namespace=namespace,
            )
            removed += 1
        return removed
