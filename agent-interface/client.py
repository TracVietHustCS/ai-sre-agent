"""Client abstraction for talking to either MockBackend or live FastAPI agent-backend."""

from __future__ import annotations

import os
from typing import Protocol

import httpx

from mock_backend import SCENARIOS, MockBackend
from schemas import AgentResponse, DecisionAction, PodInfo, ScenarioInfo


class BackendClient(Protocol):
    is_mock: bool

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


class MockClientAdapter:
    """Thin adapter marking MockBackend as mock mode."""

    is_mock = True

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
    """HTTP client targeting FastAPI agent-backend (DASHBOARD_MOCK=0)."""

    is_mock = False

    def __init__(self, base_url: str, timeout: float = 120.0) -> None:
        self.base_url = base_url.rstrip("/")
        self._timeout = timeout

    def _client(self) -> httpx.Client:
        return httpx.Client(base_url=self.base_url, timeout=self._timeout)

    def list_namespaces(self) -> list[str]:
        try:
            with self._client() as client:
                resp = client.get("/api/namespaces")
                resp.raise_for_status()
                return list(resp.json().get("namespaces", ["demo"]))
        except Exception:
            return ["demo", "default"]

    def list_scenarios(self) -> list[ScenarioInfo]:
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
        with self._client() as client:
            resp = client.post("/api/cleanup", json={"namespace": namespace})
            resp.raise_for_status()
            return int(resp.json().get("removed", 0))

    def query(self, thread_id: str, prompt: str, namespace: str) -> AgentResponse:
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

    def decide(
        self,
        thread_id: str,
        action: DecisionAction,
        feedback: str | None = None,
    ) -> AgentResponse:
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


def is_mock_enabled() -> bool:
    return os.getenv("DASHBOARD_MOCK", "1").strip().lower() in {"1", "true", "yes"}


def get_backend_url() -> str:
    return os.getenv("AGENT_BACKEND_URL", "http://localhost:8000")
