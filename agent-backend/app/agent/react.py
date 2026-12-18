"""Vòng ReAct dùng trong node diagnose: LLM gọi tool đọc cho tới khi đủ bằng chứng.

Cùng logic với scripts/try_react.py (script đó giữ nguyên để thử tay), khác ở chỗ:
- trả về các "bước" (step) để dashboard hiển thị, thay vì in ra màn hình;
- ghi usage theo từng lần gọi LLM để main.py tính token/chi phí.
"""
from __future__ import annotations

import json
import time
from dataclasses import dataclass, field

from langchain_core.messages import HumanMessage, SystemMessage, ToolMessage

from app.infra.llm import get_model
from app.tools.read import READ_TOOLS

DIAGNOSE_SYSTEM = """You are an SRE diagnosing a Kubernetes problem using read-only tools. Rules:
- Start with list_pods to get exact pod names. Never guess a name.
- For an unhealthy pod, read describe_pod and get_pod_events first. Read logs (previous=True if it restarted) when a container crashes.
- Compare what the pod requires with what the cluster has (node labels and taints, ConfigMaps, image tags, memory limits).
- If the pod depends on another workload in the namespace, check that workload too.
- Quote evidence verbatim from tool output. Do not propose or make changes.
- Stop calling tools as soon as the root cause is clear, then answer in at most 5 sentences."""

TOOLS = {t.name: t for t in READ_TOOLS}


@dataclass
class ReactResult:
    transcript: list[str] = field(default_factory=list)   # bằng chứng dạng text cho bước structured
    steps: list[dict] = field(default_factory=list)       # AgentStep cho dashboard
    usage: list[dict] = field(default_factory=list)       # mỗi lần gọi LLM: {tier, input, output}
    stop: str = ""


def _text(content) -> str:
    if isinstance(content, str):
        return content.strip()
    return " ".join(b.get("text", "") for b in content if isinstance(b, dict)).strip()


def run_tool(call: dict) -> str:
    """Chạy một tool_call; tool lạ hay tham số sai đều thành text để LLM tự sửa."""
    tool = TOOLS.get(call["name"])
    if tool is None:
        return f"Error: unknown tool {call['name']!r}. Available: {', '.join(TOOLS)}"
    try:
        return tool.invoke(call["args"])
    except Exception as exc:  # noqa: BLE001
        return f"Error calling {call['name']} with {call['args']}: {exc}. Fix the arguments and try again."


def usage_of(msg, tier: str, node: str) -> dict:
    meta = getattr(msg, "usage_metadata", None) or {}
    return {
        "node": node,
        "tier": tier,
        "input": int(meta.get("input_tokens", 0)),
        "output": int(meta.get("output_tokens", 0)),
    }


def run_react(task: str, tier: str, max_steps: int = 12) -> ReactResult:
    llm = get_model(tier).bind_tools(READ_TOOLS)
    messages = [SystemMessage(DIAGNOSE_SYSTEM), HumanMessage(task)]
    res = ReactResult()
    for _ in range(max_steps):
        ai = llm.invoke(messages)
        res.usage.append(usage_of(ai, tier, "diagnose"))
        messages.append(ai)
        text = _text(ai.content)
        if text:
            res.transcript.append(f"Assistant: {text}")
        if not ai.tool_calls:
            res.stop = "answered"
            return res
        for call in ai.tool_calls:
            t0 = time.monotonic()
            result = run_tool(call)
            ms = int((time.monotonic() - t0) * 1000)
            args = json.dumps(call["args"], ensure_ascii=False)
            messages.append(ToolMessage(result, tool_call_id=call["id"], name=call["name"]))
            res.transcript.append(f"> {call['name']}({args})\n{result}")
            res.steps.append({
                "node": "diagnose",
                "title": f"Đọc cluster: {call['name']}",
                "detail": f"{args}\n{result[:400]}",
                "tool_name": call["name"],
                "duration_ms": ms,
            })
    res.stop = f"stopped after {max_steps} steps"
    return res
