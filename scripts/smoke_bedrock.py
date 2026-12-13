"""Smoke test cho LiteLLM + Amazon Bedrock.

Gọi LiteLLM bằng ChatOpenAI của LangChain (đúng cách agent-backend sẽ gọi) và kiểm tra
6 khả năng mà agent cần, trên từng tên model trong infra/litellm/config.yaml.

Chạy (LiteLLM phải đang chạy: cd infra && docker compose up -d postgres litellm):
    python -m venv ~/.venvs/ai-sre-smoke
    ~/.venvs/ai-sre-smoke/bin/pip install -r scripts/requirements-smoke.txt
    ~/.venvs/ai-sre-smoke/bin/python scripts/smoke_bedrock.py            # cả 4 model
    ~/.venvs/ai-sre-smoke/bin/python scripts/smoke_bedrock.py cheap      # một model

Đọc LITELLM_MASTER_KEY từ biến môi trường hoặc infra/.env. Chi phí mỗi lần chạy đủ 4 model:
dưới $0,05.
"""

from __future__ import annotations

import os
import sys
import time
from pathlib import Path
from typing import Callable

from langchain_core.messages import AIMessage, HumanMessage, SystemMessage, ToolMessage
from langchain_core.tools import tool
from langchain_openai import ChatOpenAI
from pydantic import BaseModel, Field

ROOT = Path(__file__).resolve().parent.parent
BASE_URL = os.environ.get("LITELLM_URL", "http://127.0.0.1:4000/v1")
MODELS = ["cheap", "strong", "cheap-backup", "strong-backup"]
MAX_TOKENS = 1024  # gpt-oss là model reasoning: cần đủ token cho phần "suy nghĩ"


def master_key() -> str:
    key = os.environ.get("LITELLM_MASTER_KEY")
    if key:
        return key
    env = ROOT / "infra" / ".env"
    for line in env.read_text().splitlines():
        if line.startswith("LITELLM_MASTER_KEY="):
            return line.split("=", 1)[1].strip()
    sys.exit("Không tìm thấy LITELLM_MASTER_KEY (biến môi trường hoặc infra/.env)")


# ---- tool giả lập, giống kiểu read tool của agent ----

@tool
def get_pod_status(namespace: str, pod: str) -> str:
    """Get the status, restart count and last termination reason of a Kubernetes pod."""
    return "stub"


@tool
def get_pod_logs(namespace: str, pod: str, previous: bool = False) -> str:
    """Get logs of a pod's container. Set previous=true to read logs of the last crashed run."""
    return "stub"


TOOLS = [get_pod_status, get_pod_logs]
SYSTEM = SystemMessage(
    "You are an SRE agent for Kubernetes. Use the provided tools to investigate. "
    "Be concise."
)


class CriticVerdict(BaseModel):
    """Review of a proposed Kubernetes fix."""

    accept: bool = Field(description="true if the fix addresses the root cause")
    reason: str = Field(description="one short sentence")


# ---- các bài test: trả về (PASS / WARN / FAIL, ghi chú) ----
# WARN = giới hạn đã biết, không chặn agent (ghi trong docs/design/bedrock.md, Bước 4).

def t_chat(llm: ChatOpenAI) -> tuple[str, str]:
    # Không dùng "pong": Nova Micro hay hiểu thành trò chơi ping-pong và trả lời "game", "Tennis".
    r = llm.invoke("What is 17 + 25? Reply with only the number.")
    text = (r.content or "").strip()
    return ("PASS" if "42" in text else "FAIL"), repr(text[:30])


def t_tool_call(llm: ChatOpenAI) -> tuple[str, str]:
    r = llm.bind_tools(TOOLS).invoke(
        [SYSTEM, HumanMessage("Check the status of pod web-7f9c in namespace demo.")]
    )
    calls = r.tool_calls
    if not calls:
        return "FAIL", f"không gọi tool; trả lời: {(r.content or '')[:40]!r}"
    c = calls[0]
    ok = c["name"] == "get_pod_status" and c["args"].get("namespace") == "demo" and "web-7f9c" in str(
        c["args"].get("pod", "")
    )
    return ("PASS" if ok else "FAIL"), f"{c['name']}({c['args']})"


def t_multi_turn(llm: ChatOpenAI) -> tuple[str, str]:
    """Sau khi tool báo OOMKilled, model phải đi tiếp đúng hướng (memory / limit)."""
    call_id = "call_1"
    msgs = [
        SYSTEM,
        HumanMessage("Pod web-7f9c in namespace demo keeps restarting. Find the root cause."),
        AIMessage(
            content="",
            tool_calls=[{"id": call_id, "name": "get_pod_status", "args": {"namespace": "demo", "pod": "web-7f9c"}}],
        ),
        ToolMessage(
            tool_call_id=call_id,
            content="Status: CrashLoopBackOff. Restart Count: 6. Last State: Terminated, "
            "Reason: OOMKilled, Exit Code: 137. Limits: memory=48Mi.",
        ),
    ]
    r = llm.bind_tools(TOOLS).invoke(msgs)
    if r.tool_calls:
        c = r.tool_calls[0]
        ok = c["name"] in {"get_pod_logs", "get_pod_status"}
        return ("PASS" if ok else "FAIL"), f"gọi tiếp {c['name']}({c['args']})"
    text = (r.content or "").lower()
    ok = any(k in text for k in ("oom", "memory", "48mi", "limit"))
    return ("PASS" if ok else "FAIL"), f"kết luận: {(r.content or '')[:60]!r}"


def t_forced_tool(llm: ChatOpenAI) -> tuple[str, str]:
    """tool_choice ép một tool cụ thể. gpt-oss-120b trên Bedrock bỏ qua (kể cả gọi thẳng Bedrock),
    vẫn gọi tool nó tự chọn: WARN, vì agent không dựa vào ép tool (Critic dùng json_schema)."""
    r = llm.bind_tools(TOOLS, tool_choice="get_pod_logs").invoke(
        [SYSTEM, HumanMessage("Pod api-1 in namespace demo crashed. Investigate.")]
    )
    names = [c["name"] for c in r.tool_calls]
    if names[:1] == ["get_pod_logs"]:
        return "PASS", f"tool_calls={names}"
    return ("WARN" if names else "FAIL"), f"bỏ qua tool_choice, tool_calls={names}"


def t_stream(llm: ChatOpenAI) -> tuple[str, str]:
    chunks, text = 0, ""
    for ch in llm.stream("List three kubectl commands to debug a crashing pod, one per line."):
        chunks += 1
        text += ch.content if isinstance(ch.content, str) else ""
    return ("PASS" if chunks > 1 and text.strip() else "FAIL"), f"{chunks} chunk, {len(text)} ký tự"


def t_critic_json(llm: ChatOpenAI) -> tuple[str, str]:
    # json_schema: đo 10 lần, strong đúng 10/10 (function_calling chỉ 8/10).
    critic = llm.with_structured_output(CriticVerdict, method="json_schema")
    v = critic.invoke(
        [
            SystemMessage("You are a strict SRE reviewer."),
            HumanMessage(
                "Diagnosis: container OOMKilled (exit 137), memory limit 48Mi.\n"
                "Proposed fix: delete the pod so it restarts.\n"
                "Does the fix address the root cause?"
            ),
        ]
    )
    if not isinstance(v, CriticVerdict):
        return "FAIL", f"kiểu sai: {type(v).__name__}"
    return ("PASS" if v.accept is False else "FAIL"), f"accept={v.accept}, reason={v.reason[:50]!r}"


TESTS: list[tuple[str, Callable[[ChatOpenAI], tuple[str, str]]]] = [
    ("chat", t_chat),
    ("tool_call", t_tool_call),
    ("multi_turn", t_multi_turn),
    ("forced_tool", t_forced_tool),
    ("stream", t_stream),
    ("critic_json", t_critic_json),
]


def main() -> int:
    models = sys.argv[1:] or MODELS
    key = master_key()
    count = {"PASS": 0, "WARN": 0, "FAIL": 0}
    for model in models:
        llm = ChatOpenAI(
            model=model, base_url=BASE_URL, api_key=key, temperature=0, max_tokens=MAX_TOKENS, timeout=120
        )
        print(f"\n== {model}")
        for name, fn in TESTS:
            t0 = time.time()
            try:
                status, note = fn(llm)
            except Exception as e:  # noqa: BLE001  ghi lỗi rồi chạy bài tiếp theo
                status, note = "FAIL", f"LỖI {type(e).__name__}: {str(e)[:120]}"
            count[status] += 1
            print(f"  {status}  {name:<12} {time.time() - t0:5.1f}s  {note}")
    print(f"\nTổng: {count['PASS']} PASS, {count['WARN']} WARN, {count['FAIL']} FAIL")
    return 1 if count["FAIL"] else 0


if __name__ == "__main__":
    sys.exit(main())
