"""Vòng ReAct trong scripts/try_react.py, với LLM giả (kịch bản sẵn) và cluster giả."""
import importlib.util
from pathlib import Path
from unittest.mock import MagicMock

import pytest
from kubernetes import client as k
from langchain_core.messages import AIMessage, ToolMessage

from app.tools import read

_spec = importlib.util.spec_from_file_location(
    "try_react", Path(__file__).resolve().parents[1] / "scripts" / "try_react.py")
try_react = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(try_react)


class ScriptedLLM:
    """Giả LLM: trả lần lượt các AIMessage đã viết sẵn, ghi lại messages nhận được mỗi lần."""
    def __init__(self, replies):
        self.replies, self.seen, self.bound = list(replies), [], None

    def bind_tools(self, tools):
        self.bound = [t.name for t in tools]
        return self

    def invoke(self, messages):
        self.seen.append(list(messages))
        return self.replies.pop(0)


def call(name, args, id_):
    return {"name": name, "args": args, "id": id_, "type": "tool_call"}


@pytest.fixture
def cluster(monkeypatch):
    core = MagicMock()
    monkeypatch.setattr(read.kube, "_core", core)
    monkeypatch.setattr(read.kube, "_apps", MagicMock())
    monkeypatch.setattr(read.kube, "_loaded", True)
    core.list_namespaced_pod.return_value = k.V1PodList(items=[])
    return core


def run(monkeypatch, replies, max_steps=5):
    fake = ScriptedLLM(replies)
    monkeypatch.setattr(try_react, "get_model", lambda tier: fake)
    out = try_react.Printer(full=True, color=False)
    return fake, try_react.react("diagnose bravo", "cheap", max_steps, out)


def test_loop_runs_tools_and_stops_when_llm_answers(monkeypatch, cluster):
    replies = [
        AIMessage("", tool_calls=[call("list_pods", {"namespace": "demo"}, "c1")],
                  usage_metadata={"input_tokens": 100, "output_tokens": 10, "total_tokens": 110}),
        AIMessage("Root cause: nodeSelector disktype=ssd matches no node."),
    ]
    fake, (transcript, usage, stop) = run(monkeypatch, replies)
    assert stop == "answered"
    assert fake.bound == [t.name for t in read.READ_TOOLS]          # LLM được cho đúng 7 tool đọc
    second_call = fake.seen[1]
    tool_msg = second_call[-1]
    assert isinstance(tool_msg, ToolMessage) and tool_msg.tool_call_id == "c1"
    assert "No pods in namespace demo" in tool_msg.content
    assert isinstance(second_call[-2], AIMessage) and second_call[-2].tool_calls   # LLM thấy lại tool_call của nó
    assert usage == {"input": 100, "output": 10, "llm_calls": 2, "tool_calls": 1}
    assert any("list_pods" in t for t in transcript) and "nodeSelector" in transcript[-1]


def test_bad_tool_and_bad_args_become_text(monkeypatch, cluster):
    replies = [
        AIMessage("", tool_calls=[call("delete_pod", {"name": "x"}, "c1"),
                                  call("get_pod_events", {"namespace": "demo"}, "c2")]),
        AIMessage("done"),
    ]
    fake, (transcript, usage, stop) = run(monkeypatch, replies)
    msgs = fake.seen[1][-2:]
    assert "unknown tool 'delete_pod'" in msgs[0].content
    assert "Fix the arguments" in msgs[1].content and "pod_name" in msgs[1].content


def test_max_steps_stops_the_loop(monkeypatch, cluster):
    replies = [AIMessage("", tool_calls=[call("list_pods", {"namespace": "demo"}, f"c{i}")]) for i in range(3)]
    _, (_, usage, stop) = run(monkeypatch, replies, max_steps=3)
    assert stop == "stopped after 3 steps" and usage["tool_calls"] == 3


def test_summarize_sends_text_not_tool_messages(monkeypatch):
    captured = {}

    class FakeStructured:
        def invoke(self, prompt):
            captured["prompt"] = prompt
            return {"raw": AIMessage("{}"), "parsed": None, "parsing_error": None}

    monkeypatch.setattr(try_react, "structured", lambda schema, include_raw: FakeStructured())
    try_react.summarize("task", ["> list_pods({})\nbravo | Pending"])
    assert all(m.type in ("system", "human") for m in captured["prompt"])
    assert "bravo | Pending" in captured["prompt"][-1].content


def test_missing_key_exits_with_code_2(monkeypatch, capsys):
    monkeypatch.delenv("LITELLM_MASTER_KEY", raising=False)
    from app.infra import llm
    llm.get_model.cache_clear()
    monkeypatch.setattr(try_react, "get_model", llm.get_model)
    assert try_react.main(["--deployment", "bravo", "--no-color"]) == 2
    assert "LITELLM_MASTER_KEY" in capsys.readouterr().out
