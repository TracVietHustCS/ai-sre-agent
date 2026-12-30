"""Client abstraction for MockBackend, direct Kubernetes cluster, and FastAPI agent-backend."""

from __future__ import annotations

import json
import os
import time
from typing import Any, Iterator, Protocol

import httpx

from mock_backend import SCENARIOS, MockBackend
from schemas import AgentResponse, AgentStep, DecisionAction, PodInfo, ScenarioInfo


class BackendClient(Protocol):
    is_mock: bool
    cluster_mode_label: str

    def list_namespaces(self) -> list[str]: ...
    def list_scenarios(self) -> list[ScenarioInfo]: ...
    def list_pods(self, namespace: str) -> list[PodInfo]: ...
    def inject_fault(self, namespace: str, scenario_key: str) -> PodInfo: ...
    def cleanup_namespace(self, namespace: str) -> int: ...
    def query(self, thread_id: str, prompt: str, namespace: str) -> AgentResponse: ...
    def decide(
        self,
        thread_id: str,
        action: DecisionAction,
        feedback: str | None = None,
    ) -> AgentResponse: ...
    def query_stream(
        self, thread_id: str, prompt: str, namespace: str
    ) -> Iterator[tuple[str, Any]]: ...
    def decide_stream(
        self,
        thread_id: str,
        action: DecisionAction,
        feedback: str | None = None,
    ) -> Iterator[tuple[str, Any]]: ...


class MockClientAdapter:
    """Thin adapter marking MockBackend as mock mode."""

    is_mock = True
    cluster_mode_label = "Chế độ giả lập (`DASHBOARD_MOCK=1`)"

    def __init__(self, backend: MockBackend) -> None:
        self._backend = backend

    def list_namespaces(self) -> list[str]:
        return self._backend.list_namespaces()

    def list_scenarios(self) -> list[ScenarioInfo]:
        return self._backend.list_scenarios()

    def list_pods(self, namespace: str) -> list[PodInfo]:
        return self._backend.list_pods(namespace)

    def inject_fault(self, namespace: str, scenario_key: str) -> PodInfo:
        return self._backend.inject_fault(namespace, scenario_key)

    def cleanup_namespace(self, namespace: str) -> int:
        return self._backend.cleanup_namespace(namespace)

    def query(self, thread_id: str, prompt: str, namespace: str) -> AgentResponse:
        return self._backend.query(thread_id, prompt, namespace)

    def decide(
        self,
        thread_id: str,
        action: DecisionAction,
        feedback: str | None = None,
    ) -> AgentResponse:
        return self._backend.decide(thread_id, action, feedback)

    def query_stream(
        self, thread_id: str, prompt: str, namespace: str
    ) -> Iterator[tuple[str, Any]]:
        resp = self._backend.query(thread_id, prompt, namespace)
        for step in resp.steps:
            time.sleep(0.25)
            yield ("step", step)
        yield ("done", resp)

    def decide_stream(
        self,
        thread_id: str,
        action: DecisionAction,
        feedback: str | None = None,
    ) -> Iterator[tuple[str, Any]]:
        resp = self._backend.decide(thread_id, action, feedback)
        for step in resp.steps:
            time.sleep(0.25)
            yield ("step", step)
        yield ("done", resp)


class LiveBackendClient:
    """Live client (DASHBOARD_MOCK=0).

    - Cluster panel (namespaces, pods, inject, cleanup): talks directly to Kubernetes
      via ``KubeCluster`` (kubeconfig / in-cluster), falling back to backend HTTP API
      if kubeconfig is unavailable.
    - Chat panel (query, decision): talks to FastAPI ``agent-backend`` over HTTP.
    """

    is_mock = False

    def __init__(self, base_url: str, timeout: float = 120.0) -> None:
        self.base_url = base_url.rstrip("/")
        self._timeout = timeout
        self._kube = self._try_init_kube()
        if self._kube is not None:
            self.cluster_mode_label = "Cluster: **Kubernetes thật** (`kubeconfig`)"
        else:
            self.cluster_mode_label = f"Cluster qua backend: `{self.base_url}`"

    @staticmethod
    def _try_init_kube():
        if os.getenv("DASHBOARD_USE_KUBE", "1").strip().lower() in {"0", "false", "no"}:
            return None
        try:
            from kube_cluster import KubeCluster

            return KubeCluster()
        except Exception:
            return None

    def _client(self) -> httpx.Client:
        return httpx.Client(base_url=self.base_url, timeout=self._timeout)

    def list_namespaces(self) -> list[str]:
        if self._kube is not None:
            try:
                return self._kube.list_namespaces()
            except Exception:
                return ["demo", "default"]
        try:
            with self._client() as client:
                resp = client.get("/api/namespaces")
                resp.raise_for_status()
                return list(resp.json().get("namespaces", ["demo"]))
        except Exception:
            return ["demo", "default"]

    def list_scenarios(self) -> list[ScenarioInfo]:
        if self._kube is not None:
            return self._kube.list_scenarios()
        try:
            with self._client() as client:
                resp = client.get("/api/scenarios")
                resp.raise_for_status()
                return [
                    ScenarioInfo(
                        key=s["key"],
                        label=s["label"],
                        category=s.get("category", "UNKNOWN"),
                        description=s.get("description", ""),
                    )
                    for s in resp.json().get("scenarios", [])
                ]
        except Exception:
            return list(SCENARIOS)

    def list_pods(self, namespace: str) -> list[PodInfo]:
        if self._kube is not None:
            return self._kube.list_pods(namespace)
        with self._client() as client:
            resp = client.get("/api/pods", params={"namespace": namespace})
            resp.raise_for_status()
            pods = []
            for p in resp.json().get("pods", []):
                pods.append(
                    PodInfo(
                        name=p["name"],
                        namespace=p.get("namespace", namespace),
                        status=p["status"],
                        health=p.get("health", "running"),
                        ready=p.get("ready", "0/1"),
                        restarts=int(p.get("restarts", 0)),
                        age=p.get("age", "-"),
                        scenario_key=p.get("scenario_key"),
                    )
                )
            return pods

    def inject_fault(self, namespace: str, scenario_key: str) -> PodInfo:
        if self._kube is not None:
            return self._kube.inject_fault(namespace, scenario_key)
        with self._client() as client:
            resp = client.post(
                "/api/inject",
                json={"namespace": namespace, "scenario": scenario_key},
            )
            resp.raise_for_status()
            p = resp.json().get("pod", {})
            return PodInfo(
                name=p.get("name", f"{scenario_key}-pod"),
                namespace=namespace,
                status=p.get("status", "Pending"),
                health=p.get("health", "error"),
                ready=p.get("ready", "0/1"),
                restarts=int(p.get("restarts", 0)),
                age=p.get("age", "1s"),
                scenario_key=scenario_key,
            )

    def cleanup_namespace(self, namespace: str) -> int:
        if self._kube is not None:
            return self._kube.cleanup_namespace(namespace)
        with self._client() as client:
            resp = client.post("/api/cleanup", json={"namespace": namespace})
            resp.raise_for_status()
            return int(resp.json().get("removed", 0))

    def query(self, thread_id: str, prompt: str, namespace: str) -> AgentResponse:
        try:
            with self._client() as client:
                resp = client.post(
                    "/api/query",
                    json={
                        "thread_id": thread_id,
                        "query": prompt,
                        "namespace": namespace,
                    },
                )
                resp.raise_for_status()
                return AgentResponse.from_dict(resp.json())
        except httpx.ConnectError:
            return AgentResponse(
                thread_id=thread_id,
                status="error",
                message=(
                    f"Chưa kết nối được tới `agent-backend` tại `{self.base_url}`.\n\n"
                    "Bảng pod bên trái đang đọc **trực tiếp từ Kubernetes** bình thường; "
                    "khi nào `agent-backend` (FastAPI) chạy ở cổng `8000` thì chat agent sẽ hoạt động."
                ),
            )

    def decide(
        self,
        thread_id: str,
        action: DecisionAction,
        feedback: str | None = None,
    ) -> AgentResponse:
        try:
            with self._client() as client:
                resp = client.post(
                    "/api/decision",
                    json={
                        "thread_id": thread_id,
                        "decision": action,
                        "feedback": feedback,
                    },
                )
                resp.raise_for_status()
                return AgentResponse.from_dict(resp.json())
        except httpx.ConnectError:
            return AgentResponse(
                thread_id=thread_id,
                status="error",
                message=f"Mất kết nối tới `agent-backend` tại `{self.base_url}`.",
            )

    def _stream_post(
        self,
        path: str,
        payload: dict[str, Any],
        thread_id: str,
        fallback_fn,
    ) -> Iterator[tuple[str, Any]]:
        try:
            with self._client() as client:
                with client.stream("POST", path, json=payload) as resp:
                    if resp.status_code in (404, 405):
                        yield ("done", fallback_fn())
                        return
                    resp.raise_for_status()
                    event_name = "message"
                    data_lines: list[str] = []
                    for line in resp.iter_lines():
                        if line == "":
                            if data_lines:
                                raw = "\n".join(data_lines)
                                data = json.loads(raw)
                                if event_name == "step":
                                    yield (
                                        "step",
                                        AgentStep(
                                            node=data.get("node", "agent"),
                                            title=data.get("title", ""),
                                            detail=data.get("detail", ""),
                                            tool_name=data.get("tool_name"),
                                            duration_ms=data.get("duration_ms"),
                                        ),
                                    )
                                elif event_name == "done":
                                    yield ("done", AgentResponse.from_dict(data))
                            event_name = "message"
                            data_lines = []
                        elif line.startswith("event:"):
                            event_name = line[6:].strip()
                        elif line.startswith("data:"):
                            data_lines.append(line[5:].strip())
        except httpx.ConnectError:
            yield (
                "done",
                AgentResponse(
                    thread_id=thread_id,
                    status="error",
                    message=(
                        f"Chưa kết nối được tới `agent-backend` tại `{self.base_url}`.\n\n"
                        "Bảng pod bên trái đang đọc **trực tiếp từ Kubernetes** bình thường; "
                        "khi nào `agent-backend` (FastAPI) chạy ở cổng `8000` thì chat agent sẽ hoạt động."
                    ),
                ),
            )

    def query_stream(
        self, thread_id: str, prompt: str, namespace: str
    ) -> Iterator[tuple[str, Any]]:
        yield from self._stream_post(
            "/api/query/stream",
            {"thread_id": thread_id, "query": prompt, "namespace": namespace},
            thread_id,
            lambda: self.query(thread_id, prompt, namespace),
        )

    def decide_stream(
        self,
        thread_id: str,
        action: DecisionAction,
        feedback: str | None = None,
    ) -> Iterator[tuple[str, Any]]:
        yield from self._stream_post(
            "/api/decision/stream",
            {"thread_id": thread_id, "decision": action, "feedback": feedback},
            thread_id,
            lambda: self.decide(thread_id, action, feedback),
        )


def is_mock_enabled() -> bool:
    return os.getenv("DASHBOARD_MOCK", "1").strip().lower() in {"1", "true", "yes"}


def get_backend_url() -> str:
    return os.getenv("AGENT_BACKEND_URL", "http://127.0.0.1:8000")
