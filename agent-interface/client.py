"""Client abstraction for MockBackend, direct Kubernetes cluster, and FastAPI agent-backend."""

from __future__ import annotations

import os
from typing import Protocol

import httpx

from mock_backend import MockBackend
from schemas import AgentResponse, DecisionAction, PodInfo, ScenarioInfo


class BackendClient(Protocol):
    is_mock: bool
    cluster_mode_label: str
    cluster_data_available: bool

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


class BackendCommunicationError(RuntimeError):
    """The FastAPI agent could not return a valid response."""


class BackendCapabilityError(RuntimeError):
    """The configured backend does not provide the requested cluster operation."""


class MockClientAdapter:
    """Thin adapter marking MockBackend as mock mode."""

    is_mock = True
    cluster_mode_label = "Chế độ giả lập (`DASHBOARD_MOCK=1`)"
    cluster_data_available = True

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


class LiveBackendClient:
    """Live client (DASHBOARD_MOCK=0).

    - Cluster panel (namespaces, pods, inject, cleanup): talks directly to Kubernetes
      via ``KubeCluster`` (kubeconfig / in-cluster).
    - Chat panel (query, decision): talks to FastAPI ``agent-backend`` over HTTP.
    """

    is_mock = False

    def __init__(self, base_url: str, timeout: float = 120.0) -> None:
        self.base_url = base_url.rstrip("/")
        self._timeout = timeout
        self.cluster_error: str | None = None
        try:
            self._kube = self._try_init_kube()
        except Exception as exc:
            self._kube = None
            self.cluster_error = type(exc).__name__
        if self._kube is not None:
            self.cluster_mode_label = "Cluster: **Kubernetes thật** (`kubeconfig`)"
        else:
            self.cluster_mode_label = "FastAPI only: backend has no cluster inventory endpoints"

    @property
    def cluster_data_available(self) -> bool:
        return self._kube is not None

    @staticmethod
    def _try_init_kube():
        if os.getenv("DASHBOARD_USE_KUBE", "1").strip().lower() in {"0", "false", "no"}:
            return None

        from kube_cluster import KubeCluster

        return KubeCluster()

    def _client(self) -> httpx.Client:
        return httpx.Client(base_url=self.base_url, timeout=self._timeout)

    def _require_cluster(self, capability: str) -> None:
        if self._kube is None:
            raise BackendCapabilityError(
                f"The FastAPI backend does not provide {capability}. "
                "Enable Kubernetes access with DASHBOARD_USE_KUBE=1 to use this operation."
            )

    def list_namespaces(self) -> list[str]:
        self._require_cluster("namespace inventory")
        return self._kube.list_namespaces()

    def list_scenarios(self) -> list[ScenarioInfo]:
        self._require_cluster("demo scenarios")
        return self._kube.list_scenarios()

    def list_pods(self, namespace: str) -> list[PodInfo]:
        self._require_cluster("pod inventory")
        return self._kube.list_pods(namespace)

    def inject_fault(self, namespace: str, scenario_key: str) -> PodInfo:
        self._require_cluster("fault injection")
        return self._kube.inject_fault(namespace, scenario_key)

    def cleanup_namespace(self, namespace: str) -> int:
        self._require_cluster("namespace cleanup")
        return self._kube.cleanup_namespace(namespace)

    @staticmethod
    def _http_error_detail(response: httpx.Response) -> str:
        try:
            body = response.json()
        except ValueError:
            body = response.text
        if isinstance(body, dict):
            body = body.get("detail", body.get("message", response.text))
        detail = body if isinstance(body, str) else str(body)
        return detail.strip()[:300]

    def _agent_request(
        self,
        path: str,
        payload: dict,
        thread_id: str,
    ) -> AgentResponse:
        try:
            with self._client() as client:
                response = client.post(path, json=payload)
                response.raise_for_status()
        except httpx.TimeoutException as exc:
            raise BackendCommunicationError(
                f"Request to {path} timed out after {self._timeout:g} seconds."
            ) from exc
        except httpx.HTTPStatusError as exc:
            detail = self._http_error_detail(exc.response)
            suffix = f": {detail}" if detail else ""
            raise BackendCommunicationError(
                f"Backend returned HTTP {exc.response.status_code} for {path}{suffix}"
            ) from exc
        except httpx.RequestError as exc:
            raise BackendCommunicationError(
                f"Could not reach the FastAPI backend at {self.base_url}: {exc}"
            ) from exc

        try:
            data = response.json()
            if not isinstance(data, dict):
                raise ValueError("response JSON must be an object")
            result = AgentResponse.from_dict(data)
            if result.thread_id != thread_id:
                raise ValueError("response thread_id does not match the request")
            return result
        except (ValueError, TypeError, AttributeError, KeyError) as exc:
            raise BackendCommunicationError(
                f"Backend returned an invalid response for {path}: {exc}"
            ) from exc

    def query(self, thread_id: str, prompt: str, namespace: str) -> AgentResponse:
        return self._agent_request(
            "/api/query",
            {"thread_id": thread_id, "query": prompt, "namespace": namespace},
            thread_id,
        )

    def decide(
        self,
        thread_id: str,
        action: DecisionAction,
        feedback: str | None = None,
    ) -> AgentResponse:
        return self._agent_request(
            "/api/decision",
            {
                "thread_id": thread_id,
                "decision": action,
                "feedback": feedback,
            },
            thread_id,
        )


def is_mock_enabled() -> bool:
    return os.getenv("DASHBOARD_MOCK", "1").strip().lower() in {"1", "true", "yes"}


def get_backend_url() -> str:
    return os.getenv("AGENT_BACKEND_URL", "http://127.0.0.1:8000")
