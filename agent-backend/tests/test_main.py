"""API FastAPI theo đúng hợp đồng của agent-interface, đi qua HTTP thật (TestClient), graph dùng đồ giả."""
import pytest
from fastapi.testclient import TestClient

from app import main
from conftest import diagnosis, proposal


@pytest.fixture
def api(fake):
    with TestClient(main.app) as c:          # chạy lifespan: không có DATABASE_URL → InMemorySaver
        yield c


def q(api, tid="u1", text="Pod bravo in namespace demo is unhealthy. Fix it."):
    r = api.post("/api/query", json={"thread_id": tid, "query": text, "namespace": "demo"})
    assert r.status_code == 200
    return r.json()


def d(api, decision, tid="u1", feedback=None):
    r = api.post("/api/decision", json={"thread_id": tid, "decision": decision, "feedback": feedback})
    assert r.status_code == 200
    return r.json()


def test_query_then_approve_matches_contract(api, fake):
    fake.structured["Diagnosis"] = [diagnosis()]
    fake.structured["Proposal"] = [proposal()]
    r = q(api)
    assert set(r) == {"thread_id", "status", "message", "steps", "proposal", "ai_context", "usage"}
    assert r["status"] == "awaiting_approval" and r["thread_id"] == "u1"
    assert r["proposal"]["root_cause"].startswith("nodeSelector")
    assert "patch_pod_template(" in r["proposal"]["action_preview"] and "disktype" in r["proposal"]["action_preview"]
    assert r["proposal"]["target_pod"] == "bravo-1"
    assert [s["node"] for s in r["steps"]] == ["route", "diagnose", "propose"]
    assert set(r["steps"][0]) == {"node", "title", "detail", "tool_name", "duration_ms"}
    assert r["ai_context"]["router_tier"] == "cheap" and r["ai_context"]["rag_sources"] == []
    assert r["usage"]["prompt_tokens"] == 3000 and r["usage"]["cost_usd"] > 0

    r2 = d(api, "approve")
    assert r2["status"] == "completed" and "Đã sửa" in r2["message"]
    assert [s["node"] for s in r2["steps"]] == ["approval", "apply", "verify"]   # chỉ các bước MỚI
    assert r2["proposal"] is None


def test_reject(api, fake):
    fake.structured["Diagnosis"] = [diagnosis()]
    fake.structured["Proposal"] = [proposal()]
    q(api)
    r = d(api, "reject")
    assert r["status"] == "rejected" and "Không có thay đổi" in r["message"]


def test_feedback_returns_a_new_proposal(api, fake):
    fake.structured["Diagnosis"] = [diagnosis()]
    fake.structured["Proposal"] = [proposal(), proposal(summary="Keep selector, change value")]
    q(api)
    r = d(api, "feedback", feedback="keep a selector")
    assert r["status"] == "awaiting_approval" and "Keep selector" in r["proposal"]["fix_summary"]


def test_escalated_status_and_message(api, fake):
    fake.structured["Diagnosis"] = [
        diagnosis(
            "APP_DEPENDENCY_FAILURE",
            fixable=False,
            root_cause="db:5432 refused",
            evidence=["error: connection refused"],
        )
    ]
    r = q(api)
    assert r["status"] == "escalated" and r["message"].startswith("**Escalated")
    assert "connection refused" in r["message"] and r["proposal"] is None


def test_guessed_values_are_flagged_for_the_approver(api, fake):
    fake.structured["Diagnosis"] = [diagnosis("MISSING_CONFIG", target_deployment="delta")]
    fake.structured["Proposal"] = [
        proposal(
            "create_configmap",
            args={"namespace": "demo", "name": "app-config", "data": {"mode": "production"}},
            values_are_guesses=True,
        )
    ]
    r = q(api)
    assert "do agent đoán" in r["proposal"]["fix_summary"]


def test_decision_without_pending_proposal_is_an_error(api, fake):
    r = d(api, "approve", tid="nobody")
    assert r["status"] == "error" and "không có đề xuất" in r["message"]


def test_new_query_while_waiting_does_not_start_a_new_case(api, fake):
    fake.structured["Diagnosis"] = [diagnosis()]
    fake.structured["Proposal"] = [proposal()]
    q(api)
    r = q(api, text="another question")
    assert r["status"] == "awaiting_approval" and "chờ duyệt" in r["message"] and r["steps"] == []


def test_llm_failure_becomes_error_status(api, fake, monkeypatch):
    from app.agent import react

    def boom(tier):
        raise ConnectionError("LiteLLM unreachable")

    monkeypatch.setattr(react, "get_model", boom)
    r = q(api)
    assert r["status"] == "error" and "ConnectionError" in r["message"] and "Traceback" not in r["message"]


def test_bad_request_is_rejected_by_schema(api, fake):
    r = api.post("/api/decision", json={"thread_id": "u1", "decision": "delete-everything"})
    assert r.status_code == 422


def test_healthz(api):
    assert api.get("/healthz").json() == {"ok": True}


def test_api_real_ml_result_selects_llm_tier(api, fake, monkeypatch):
    from unittest.mock import MagicMock
    from app.agent import react

    monkeypatch.setenv("ML_ROUTING_ENABLED", "1")
    monkeypatch.setenv("ML_ROUTER_MODE", "rule")
    monkeypatch.delenv("ML_MODEL_DIRECTORY", raising=False)
    monkeypatch.delenv("ML_ROUTER_ROOT", raising=False)
    model = MagicMock(side_effect=react.get_model)
    monkeypatch.setattr(react, "get_model", model)
    fake.structured["Diagnosis"] = [diagnosis("HEALTHY")]
    response = api.post("/api/query", json={
        "thread_id": "real-ml", "namespace": "demo", "query": "Investigate svc-02",
        "target_deployment": "svc-02",
        "incident_text": 'Events:\n  Warning Failed Failed to pull image "nginx:bad": manifest unknown',
    })
    assert response.status_code == 200
    ctx = response.json()["ai_context"]
    assert ctx["routing_method"] == "evidence_risk_heuristic_v1"
    assert ctx["classifier_label"]
    model.assert_called_once_with(ctx["router_tier"])


def test_api_limits_incident_text(api):
    response = api.post("/api/query", json={"thread_id": "too-long", "query": "investigate", "incident_text": "x" * 24001})
    assert response.status_code == 422


def test_detector_alert_starts_one_agent_case(api, fake):
    fake.structured["Diagnosis"] = [diagnosis("HEALTHY", target_deployment="shop-api")]
    alert = {
        "source": "anomaly-detector-if-v2",
        "namespace": "demo",
        "deployment": "shop-api",
        "metric": "req_rate",
        "value": 9.5,
        "normal": 1.5,
        "started_at": "2026-12-30T10:00:00+00:00",
        "detail": {"rule": "isolation-forest-v2"},
        "snapshot": {"req_rate": 9.5},
    }
    response = api.post("/api/alerts", json=alert)
    assert response.status_code == 202
    thread_id = response.json()["thread_id"]
    state = main.app.state.graph.get_state(main._config(thread_id)).values
    assert state["namespace"] == "demo"
    assert state["target_deployment"] == "shop-api"
    assert '"req_rate": 9.5' in state["incident_text"]

    duplicate = api.post("/api/alerts", json=alert)
    assert duplicate.status_code == 202
    assert duplicate.json() == {"thread_id": thread_id, "status": "already_received"}


def test_detector_alert_rejects_invalid_payload(api):
    response = api.post("/api/alerts", json={"namespace": "demo", "deployment": "shop-api"})
    assert response.status_code == 422


def _parse_sse(text: str) -> list[tuple[str, dict]]:
    import json

    events: list[tuple[str, dict]] = []
    event = "message"
    data_lines: list[str] = []
    for line in text.splitlines():
        if line == "":
            if data_lines:
                events.append((event, json.loads("\n".join(data_lines))))
            event = "message"
            data_lines = []
        elif line.startswith("event:"):
            event = line[6:].strip()
        elif line.startswith("data:"):
            data_lines.append(line[5:].strip())
    return events


def test_query_and_decision_stream_emit_steps_then_done(api, fake):
    fake.structured["Diagnosis"] = [diagnosis()]
    fake.structured["Proposal"] = [proposal()]
    r = api.post(
        "/api/query/stream",
        json={"thread_id": "s1", "query": "Pod bravo in namespace demo is unhealthy. Fix it.", "namespace": "demo"},
    )
    assert r.status_code == 200
    assert r.headers["content-type"].startswith("text/event-stream")
    events = _parse_sse(r.text)
    step_nodes = [data["node"] for ev, data in events if ev == "step"]
    done_payloads = [data for ev, data in events if ev == "done"]
    assert step_nodes == ["route", "diagnose", "propose"]
    assert len(done_payloads) == 1
    assert done_payloads[0]["status"] == "awaiting_approval"

    r2 = api.post(
        "/api/decision/stream",
        json={"thread_id": "s1", "decision": "approve"},
    )
    assert r2.status_code == 200
    events2 = _parse_sse(r2.text)
    step_nodes2 = [data["node"] for ev, data in events2 if ev == "step"]
    done2 = [data for ev, data in events2 if ev == "done"]
    assert step_nodes2 == ["approval", "apply", "verify"]
    assert len(done2) == 1
    assert done2[0]["status"] == "completed"
