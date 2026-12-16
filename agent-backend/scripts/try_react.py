"""Chạy thử vòng ReAct với LLM THẬT qua LiteLLM: LLM tự gọi 7 tool đọc để chẩn đoán một deployment lỗi.

Đây là vòng lặp agent viết tay, chưa có LangGraph, để thấy rõ từng lượt:
    LLM nhận câu hỏi + schema 7 tool → trả tool_call → code chạy tool → gửi kết quả lại → lặp
    → LLM ngừng gọi tool → bước cuối: model strong viết lại thành object Diagnosis (JSON đúng schema).
Không có tool ghi: script này chỉ chẩn đoán, không thay đổi cluster.

Cần: LiteLLM đang chạy, LITELLM_MASTER_KEY trong môi trường, kubeconfig, các ca lỗi trong namespace demo.
    set -a; . ../infra/.env; set +a
    kubectl apply -f scripts/demo-faults.yaml
    python scripts/try_react.py --deployment bravo                 # model cheap (mặc định)
    python scripts/try_react.py --deployment bravo --tier strong
    python scripts/try_react.py --task "Something is wrong in namespace demo, find it"
"""
from __future__ import annotations

import argparse
import json
import sys
import time
from pathlib import Path
from typing import Optional

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))     # để import được gói app/

from langchain_core.messages import HumanMessage, SystemMessage, ToolMessage   # noqa: E402
from pydantic import BaseModel, Field                                          # noqa: E402

from app.infra.llm import LLMConfigError, estimate_cost, get_model, structured  # noqa: E402
from app.tools.read import READ_TOOLS                                           # noqa: E402

SYSTEM = """You are an SRE diagnosing a Kubernetes problem using read-only tools. Rules:
- Start with list_pods to get exact pod names. Never guess a name.
- For an unhealthy pod, read describe_pod and get_pod_events first. Read logs (previous=True if it restarted) when a container crashes.
- Compare what the pod requires with what the cluster has (node labels and taints, ConfigMaps, image tags, memory limits).
- Quote evidence verbatim from tool output. Do not propose or make changes.
- Stop calling tools as soon as the root cause is clear, then answer in at most 5 sentences."""

SUMMARIZE = """Turn the investigation below into a diagnosis. Use only facts that appear in it; copy evidence lines verbatim. If the cause is outside the cluster (external database, missing credentials, application bug), set fixable_in_cluster to false."""


class Diagnosis(BaseModel):
    """Bản nháp của schema Diagnosis (bản chính sẽ nằm ở app/agent/schemas.py)."""
    deployment: str
    category: str = Field(description="short snake_case label, e.g. node_selector_mismatch, image_pull_error, "
                                      "missing_configmap, crash_loop, oom_killed, external_dependency, healthy")
    root_cause: str = Field(description="one sentence")
    evidence: list[str] = Field(description="lines copied verbatim from tool output")
    fixable_in_cluster: bool = Field(description="can a change inside this namespace fix it?")
    suggested_fix: str = Field(description="one sentence; what a human or the agent should change")
    confidence: float = Field(ge=0, le=1)


TOOLS = {t.name: t for t in READ_TOOLS}


# ----------------------------------------------------------------------------- in ra màn hình

class Printer:
    def __init__(self, full: bool, color: bool = True):
        self.full, self.c = full, color

    def _p(self, code: str, text: str) -> None:
        print(f"\033[{code}m{text}\033[0m" if self.c else text)

    def header(self, text: str) -> None:
        self._p("1;37", f"\n=== {text} ===")

    def thought(self, step: int, text: str) -> None:
        self._p("35", f"\n[{step}] LLM: {text}")

    def call(self, step: int, name: str, args: dict) -> None:
        self._p("1;36", f"\n[{step}] ▶ {name}({json.dumps(args, ensure_ascii=False)})")

    def result(self, text: str) -> None:
        lines = text.splitlines()
        if not self.full and len(lines) > 12:
            lines = lines[:12] + [f"... ({len(lines) - 12} more lines, use --full)"]
        print("\n".join("    " + x for x in lines))

    def warn(self, text: str) -> None:
        self._p("33", text)


# ----------------------------------------------------------------------------- vòng ReAct

def _text(content) -> str:
    """content của AIMessage có thể là chuỗi hoặc list block (tuỳ nhà cung cấp): lấy phần chữ."""
    if isinstance(content, str):
        return content.strip()
    return " ".join(b.get("text", "") for b in content if isinstance(b, dict)).strip()


def run_tool(call: dict) -> str:
    """Chạy một tool_call. Mọi lỗi (tool lạ, tham số sai) thành text để LLM tự sửa, không làm sập vòng lặp."""
    tool = TOOLS.get(call["name"])
    if tool is None:
        return f"Error: unknown tool {call['name']!r}. Available: {', '.join(TOOLS)}"
    try:
        return tool.invoke(call["args"])
    except Exception as exc:  # noqa: BLE001  - thường là tham số sai schema
        return f"Error calling {call['name']} with {call['args']}: {exc}. Fix the arguments and try again."


def _add_usage(usage: dict, msg) -> None:
    meta = getattr(msg, "usage_metadata", None) or {}
    usage["input"] += meta.get("input_tokens", 0)
    usage["output"] += meta.get("output_tokens", 0)
    usage["llm_calls"] += 1


def react(task: str, tier: str, max_steps: int, out: Printer):
    """Trả (transcript, usage, stop_reason). transcript là bằng chứng dạng text cho bước tóm tắt."""
    llm = get_model(tier).bind_tools(READ_TOOLS)          # gửi kèm schema 7 tool trong MỖI lần gọi
    messages = [SystemMessage(SYSTEM), HumanMessage(task)]
    transcript: list[str] = []
    usage = {"input": 0, "output": 0, "llm_calls": 0, "tool_calls": 0}

    for step in range(1, max_steps + 1):
        ai = llm.invoke(messages)
        _add_usage(usage, ai)
        messages.append(ai)                                # LLM phải thấy lại chính tool_call nó đã gửi
        text = _text(ai.content)
        if text:
            out.thought(step, text)
            transcript.append(f"Assistant: {text}")
        if not ai.tool_calls:                              # không gọi tool nữa = LLM cho là đã đủ
            return transcript, usage, "answered"
        for call in ai.tool_calls:
            out.call(step, call["name"], call["args"])
            result = run_tool(call)
            out.result(result)
            usage["tool_calls"] += 1
            # tool_call_id ghép kết quả với đúng yêu cầu; thiếu hoặc sai id thì API báo lỗi
            messages.append(ToolMessage(result, tool_call_id=call["id"], name=call["name"]))
            transcript.append(f"> {call['name']}({json.dumps(call['args'], ensure_ascii=False)})\n{result}")
    return transcript, usage, f"stopped after {max_steps} steps"


def summarize(task: str, transcript: list[str]):
    """Bước cuối: strong + json_schema. Gửi bằng chứng dạng TEXT, không gửi lại tool message gốc
    (một số nhà cung cấp, như Bedrock Converse, đòi khai báo tool khi lịch sử có tool call)."""
    prompt = [SystemMessage(SUMMARIZE),
              HumanMessage(f"Task: {task}\n\nInvestigation:\n\n" + "\n\n".join(transcript))]
    return structured(Diagnosis, include_raw=True).invoke(prompt)


# ----------------------------------------------------------------------------- main

def main(argv: Optional[list[str]] = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--deployment", "-d", help="deployment cần chẩn đoán, vd bravo")
    ap.add_argument("--task", help="câu hỏi tự do, thay cho --deployment")
    ap.add_argument("--namespace", "-n", default="demo")
    ap.add_argument("--tier", choices=["cheap", "strong"], default="cheap", help="model cho vòng ReAct")
    ap.add_argument("--max-steps", type=int, default=12)
    ap.add_argument("--full", action="store_true", help="in đầy đủ output của tool")
    ap.add_argument("--no-color", action="store_true")
    a = ap.parse_args(argv)
    if not a.deployment and not a.task:
        ap.error("cần --deployment hoặc --task")
    task = a.task or (f"Pods of deployment '{a.deployment}' in namespace '{a.namespace}' are not healthy. "
                      f"Find the root cause.")
    out = Printer(full=a.full, color=not a.no_color)

    out.header(f"ReAct với model '{a.tier}', tối đa {a.max_steps} lượt")
    print(f"Task: {task}")
    t0 = time.time()
    try:
        transcript, usage, stop = react(task, a.tier, a.max_steps, out)
        out.header(f"Kết thúc vòng lặp: {stop}. Tóm tắt bằng model 'strong' (json_schema)")
        res = summarize(task, transcript)
    except LLMConfigError as exc:
        out.warn(f"Thiếu cấu hình: {exc}")
        return 2
    except Exception as exc:  # noqa: BLE001
        out.warn(f"Lỗi khi gọi LLM: {type(exc).__name__}: {exc}")
        out.warn(_hint(exc))
        return 1

    raw, diag, err = res["raw"], res["parsed"], res["parsing_error"]
    if diag is None:
        out.warn(f"Model không trả về JSON đúng schema: {err}")
        print(_text(raw.content)[:2000])
    else:
        print(json.dumps(diag.model_dump(), indent=2, ensure_ascii=False))

    s_meta = getattr(raw, "usage_metadata", None) or {}
    s_in, s_out = s_meta.get("input_tokens", 0), s_meta.get("output_tokens", 0)
    cost = estimate_cost(a.tier, usage["input"], usage["output"]) + estimate_cost("strong", s_in, s_out)
    out.header("Thống kê")
    print(f"Lượt gọi LLM (ReAct): {usage['llm_calls']}   Lượt gọi tool: {usage['tool_calls']}")
    print(f"Token ReAct ({a.tier}): vào {usage['input']}, ra {usage['output']}   "
          f"Token tóm tắt (strong): vào {s_in}, ra {s_out}")
    print(f"Chi phí ước tính: ${cost:.5f}   Thời gian: {time.time() - t0:.1f}s   (số thật: LiteLLM UI > Logs)")
    return 0 if diag is not None else 1


def _hint(exc: Exception) -> str:
    name, msg = type(exc).__name__, str(exc)
    if "Connection" in name or "Connect" in msg:
        return "→ Không tới được LiteLLM. Kiểm tra: curl -s http://127.0.0.1:4000/health/liveliness"
    if "401" in msg or "Authentication" in name:
        return "→ Sai LITELLM_MASTER_KEY. Nạp lại: set -a; . infra/.env; set +a"
    if "Budget" in msg:
        return "→ Hết max_budget của LiteLLM trên máy này. Báo người phụ trách Bedrock."
    if "AccessDenied" in msg:
        return "→ Bedrock từ chối: key AWS hoặc IAM policy (xem docs litellm-bedrock.md mục 8)."
    return "→ Xem log: docker compose logs litellm --tail 50"


if __name__ == "__main__":
    sys.exit(main())
