"""Đồ giả cho test graph và API: LLM theo kịch bản, tool ghi giả, verify giả, cluster giả.

Fixture fake KHÔNG tự bật (không autouse): chỉ test nào xin nó mới bị thay.
Các test cũ không bị ảnh hưởng.
"""
from unittest.mock import MagicMock

import pytest
from kubernetes import client as k
from langchain_core.messages import AIMessage

from app.agent import nodes, react
from app.agent.state import Diagnosis, Proposal
from app.tools import read
from app.tools.write import WriteResult

USAGE = {"input_tokens": 1000, "output_tokens": 100, "total_tokens": 1100}


def diagnosis(category="SCHEDULING_CONSTRAINT", fixable=True, **kw):
    base = dict(
        category=category,
        target_deployment="bravo",
        target_pod="bravo-1",
        root_cause="nodeSelector disktype=ssd matches no node",
        evidence=["NodeSelector: disktype=ssd"],
        fixable_in_cluster=fixable,
        confidence=0.9,
    )
    base.update(kw)
    return Diagnosis(**base)


def proposal(action="patch_pod_template", args=None, **kw):
    if args is None and action == "patch_pod_template":
        args = {"namespace": "demo", "deployment": "bravo", "patch": {"clearNodeSelector": True}}
    base = dict(
        action=action,
        tool_args=args,
        summary="Remove the nodeSelector",
        risk="low",
        values_are_guesses=False,
    )
    base.update(kw)
    return Proposal.model_validate(base)


class Fake:
    def __init__(self):
        self.react_replies: list[AIMessage] = []           # trả lời của LLM trong vòng ReAct
        self.structured: dict[str, list] = {"Diagnosis": [], "Proposal": []}
        self.prompts: dict[str, list] = {"Diagnosis": [], "Proposal": []}
        self.writes: list[tuple] = []                       # (tool, args, preview_only)
        self.write_results: list[WriteResult] = []          # kết quả theo thứ tự cho lần ghi THẬT
        self.preview_results: list[WriteResult] = []        # kết quả theo thứ tự cho lần preview
        self.undos: list[WriteResult] = []
        self.verify_results: list[dict] = []
        self.core = MagicMock()


class _ScriptedLLM:
    def __init__(self, fake):
        self.fake = fake

    def bind_tools(self, tools):
        return self

    def invoke(self, messages):
        return self.fake.react_replies.pop(0) if self.fake.react_replies else AIMessage("done", usage_metadata=USAGE)


class _Structured:
    def __init__(self, fake, name):
        self.fake, self.name = fake, name

    def invoke(self, prompt):
        self.fake.prompts[self.name].append(prompt)
        queue = self.fake.structured[self.name]
        parsed = queue.pop(0) if queue else None
        return {
            "raw": AIMessage("{}", usage_metadata=USAGE),
            "parsed": parsed,
            "parsing_error": None if parsed is not None else "no scripted reply",
        }


@pytest.fixture
def fake(monkeypatch):
    f = Fake()
    monkeypatch.setattr(react, "get_model", lambda tier: _ScriptedLLM(f))
    monkeypatch.setattr(nodes, "structured", lambda schema, include_raw=False: _Structured(f, schema.__name__))

    def fake_execute(tool, args, *, preview_only=False):
        f.writes.append((tool, args, preview_only))
        queue = f.preview_results if preview_only else f.write_results
        if queue:
            return queue.pop(0)
        if preview_only:
            return WriteResult("previewed", tool, "would be patched", diff="-    disktype: ssd")
        return WriteResult(
            "applied",
            tool,
            "patched",
            diff="-    disktype: ssd",
            rollback={
                "tool": "rollout_undo",
                "args": {"namespace": "demo", "deployment": "bravo", "to_revision": 1},
            },
        )

    def fake_undo(result):
        f.undos.append(result)
        return WriteResult("applied", "rollout_undo", "rolled back")

    monkeypatch.setattr(nodes, "execute_write", fake_execute)
    monkeypatch.setattr(nodes, "undo", fake_undo)
    monkeypatch.setattr(
        nodes,
        "verify_deployment",
        lambda ns, name: f.verify_results.pop(0)
        if f.verify_results
        else {"ok": True, "reason": "rollout xong, 1 pod Ready", "polls": 3},
    )
    # cluster giả cho tool đọc (vòng ReAct) và cho Event của escalate
    monkeypatch.setattr(read.kube, "_core", f.core)
    monkeypatch.setattr(read.kube, "_apps", MagicMock())
    monkeypatch.setattr(read.kube, "_loaded", True)
    f.core.list_namespaced_pod.return_value = k.V1PodList(items=[])
    monkeypatch.delenv("DATABASE_URL", raising=False)
    monkeypatch.setenv("DEFAULT_TIER", "cheap")
    monkeypatch.setenv("ML_ROUTING_ENABLED", "0")
    return f
