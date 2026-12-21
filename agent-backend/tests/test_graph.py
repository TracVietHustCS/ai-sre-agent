"""Graph chạy đủ các nhánh với LLM giả + tool ghi giả + verify giả (không cần cluster/LLM thật)."""
from langchain_core.messages import AIMessage
from langgraph.checkpoint.memory import InMemorySaver
from langgraph.types import Command

from app.agent import nodes
from app.agent.graph import build_app
from app.agent.state import Diagnosis, fresh_case
from conftest import USAGE, diagnosis, proposal

CFG = {"configurable": {"thread_id": "t1"}, "recursion_limit": 60}


def start(fake, query="Pod bravo in namespace demo is Pending. Fix it."):
    app = build_app(InMemorySaver())
    app.invoke(fresh_case(query, "demo"), CFG)
    return app


def nodes_of(app):
    return [s["node"] for s in app.get_state(CFG).values["steps"]]


def test_happy_path_waits_for_approval_then_fixes(fake):
    fake.react_replies = [
        AIMessage("", tool_calls=[{"name": "list_pods", "args": {"namespace": "demo"}, "id": "c1"}], usage_metadata=USAGE),
        AIMessage("bravo needs disktype=ssd", usage_metadata=USAGE),
    ]
    fake.structured["Diagnosis"] = [diagnosis()]
    fake.structured["Proposal"] = [proposal()]
    app = start(fake)

    snap = app.get_state(CFG)
    assert snap.interrupts, "phải dừng ở approval"
    payload = snap.interrupts[0].value
    assert payload["kind"] == "approval" and "disktype" in payload["diff"]
    assert fake.writes == [
        ("patch_pod_template", {"namespace": "demo", "deployment": "bravo", "patch": {"clearNodeSelector": True}}, True)
    ]
    assert snap.values["router_tier"] == "cheap"

    app.invoke(Command(resume={"decision": "approve"}), CFG)
    v = app.get_state(CFG).values
    assert v["outcome"] == "fixed" and v["attempts"] == 1
    assert fake.writes[-1][2] is False                                   # lần ghi thật, sau duyệt
    assert nodes_of(app) == ["route", "diagnose", "diagnose", "propose", "approval", "apply", "verify"]
    assert len(v["usage_log"]) == 4                                     # 2 lượt ReAct + Diagnosis + Proposal


def test_reject_changes_nothing(fake):
    fake.structured["Diagnosis"] = [diagnosis()]
    fake.structured["Proposal"] = [proposal()]
    app = start(fake)
    app.invoke(Command(resume={"decision": "reject"}), CFG)
    v = app.get_state(CFG).values
    assert v["outcome"] == "rejected"
    assert all(preview for _, _, preview in fake.writes)                # chỉ có preview, không ghi thật


def test_feedback_goes_back_to_propose_with_the_text(fake):
    fake.structured["Diagnosis"] = [diagnosis()]
    fake.structured["Proposal"] = [proposal(), proposal(summary="Change nodeSelector instead")]
    app = start(fake)
    app.invoke(Command(resume={"decision": "feedback", "feedback": "Do not remove it, keep a selector"}), CFG)
    snap = app.get_state(CFG)
    assert snap.interrupts                                              # lại chờ duyệt đề xuất mới
    second_prompt = fake.prompts["Proposal"][1][-1].content
    assert "Do not remove it, keep a selector" in second_prompt


def test_not_fixable_escalates_without_approval(fake):
    fake.structured["Diagnosis"] = [
        diagnosis(
            "APP_DEPENDENCY_FAILURE",
            fixable=False,
            target_deployment="echo",
            target_pod="echo-1",
            root_cause="db:5432 refused",
        )
    ]
    app = start(fake)
    v = app.get_state(CFG).values
    assert not app.get_state(CFG).interrupts
    assert v["outcome"] == "escalated" and v["escalation"]["thread_id"] == "t1"
    assert fake.writes == []                                            # không có cả preview
    event = fake.core.create_namespaced_event.call_args.args[1]
    assert event.reason == "AgentEscalated" and event.involved_object.name == "echo-1"


def test_healthy_ends_without_change(fake):
    fake.structured["Diagnosis"] = [diagnosis("HEALTHY", root_cause="all pods running")]
    app = start(fake)
    assert app.get_state(CFG).values["outcome"] == "no_issue" and fake.writes == []


def test_unstructured_diagnosis_escalates(fake):
    app = start(fake)                                                   # không có Diagnosis trong kịch bản
    v = app.get_state(CFG).values
    assert v["outcome"] == "escalated" and "chẩn đoán" in v["escalation"]["reason"]


def test_blocked_preview_retries_then_escalates(fake):
    from app.tools.write import WriteResult

    fake.structured["Diagnosis"] = [diagnosis()]
    fake.structured["Proposal"] = [proposal()] * 3
    fake.preview_results = [WriteResult("blocked", "patch_pod_template", "Blocked by guardrail: x")] * 3
    app = start(fake)
    v = app.get_state(CFG).values
    assert v["outcome"] == "escalated"
    assert len(fake.prompts["Proposal"]) == 3
    assert "Blocked by guardrail" in fake.prompts["Proposal"][1][-1].content   # lý do bị chặn gửi lại cho LLM


def test_verify_fail_undoes_retries_with_strong_then_escalates(fake):
    fake.structured["Diagnosis"] = [diagnosis("OOM_KILLED", target_deployment="foxtrot")]
    fake.structured["Proposal"] = [
        proposal(
            args={
                "namespace": "demo",
                "deployment": "foxtrot",
                "patch": {"containers": {"app": {"resources": {"limits": {"memory": "256Mi"}}}}},
            }
        )
    ] * 2
    fake.verify_results = [{"ok": False, "reason": "pod foxtrot-1 chưa Ready CrashLoopBackOff", "polls": 18}] * 2
    app = start(fake)
    app.invoke(Command(resume={"decision": "approve"}), CFG)            # lần 1: sửa, verify fail, hoàn tác
    snap = app.get_state(CFG)
    assert snap.interrupts and len(fake.undos) == 1
    assert snap.values["router_tier"] == "strong"
    assert "rolled back" in fake.prompts["Proposal"][1][-1].content
    app.invoke(Command(resume={"decision": "approve"}), CFG)            # lần 2: lại fail → escalate
    v = app.get_state(CFG).values
    assert v["outcome"] == "escalated" and v["attempts"] == 2 and len(fake.undos) == 2


def test_llm_choosing_escalate(fake):
    fake.structured["Diagnosis"] = [diagnosis()]
    fake.structured["Proposal"] = [proposal("escalate", args=None, summary="Needs a node with SSD")]
    app = start(fake)
    v = app.get_state(CFG).values
    assert v["outcome"] == "escalated" and v["escalation"]["suggestion"] == "Needs a node with SSD"


def test_new_query_on_same_thread_resets_the_case(fake):
    fake.structured["Diagnosis"] = [diagnosis("HEALTHY"), diagnosis()]
    fake.structured["Proposal"] = [proposal()]
    app = start(fake)
    assert app.get_state(CFG).values["outcome"] == "no_issue"
    app.invoke(fresh_case("bravo again", "demo"), CFG)
    v = app.get_state(CFG).values
    assert app.get_state(CFG).interrupts and v["outcome"] is None and v["attempts"] == 0


def test_diagnosis_coerces_dict_target_names():
    d = Diagnosis.model_validate({
        "category": "OOM_KILLED",
        "target_deployment": {"namespace": "demo", "name": "echo"},
        "target_pod": {"namespace": "demo", "name": "echo-abc"},
        "root_cause": "Container exceeded memory limit.",
        "evidence": ["OOMKilled"],
        "fixable_in_cluster": True,
        "confidence": 0.9,
    })
    assert d.target_deployment == "echo"
    assert d.target_pod == "echo-abc"


def test_diagnose_validation_error_escalates_instead_of_crashing(fake, monkeypatch):
    class RaisingStructured:
        def invoke(self, _messages):
            Diagnosis.model_validate({"category": "OOM_KILLED", "target_deployment": 123})

    monkeypatch.setattr(nodes, "structured", lambda *_a, **_kw: RaisingStructured())
    app = start(fake)
    v = app.get_state(CFG).values
    assert v["outcome"] == "escalated"
