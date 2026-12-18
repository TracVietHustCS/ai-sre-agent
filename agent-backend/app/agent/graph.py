"""Nối 7 node thành graph và đặt TOÀN BỘ quy tắc rẽ nhánh ở đây.

START → route → diagnose ─┬→ propose ─┬→ approval ─┬→ apply ─┬→ verify ─┬→ END (fixed)
                          │           │            │         │          ├→ propose (thử lại, đã hoàn tác)
                          │           │            │         │          └→ escalate
                          │           │            │         ├→ propose (bị chặn/lỗi, thử lại)
                          │           │            │         └→ escalate (hết lượt)
                          │           │            ├→ propose (feedback)
                          │           │            └→ END (reject)
                          │           ├→ propose (đề xuất sai mẫu / bị chặn ở preview, thử lại)
                          │           ├→ escalate (ngoài phạm vi, agent chọn escalate, hết lượt)
                          │           └→ END (HEALTHY: không có lỗi)
                          └→ escalate (không lập được chẩn đoán)
escalate → END

Checkpointer lưu hồ sơ sau mỗi node theo thread_id: approval dừng (interrupt), request HTTP kết thúc,
request sau gửi Command(resume=...) với cùng thread_id thì graph chạy tiếp từ approval.
"""
from __future__ import annotations

import os
from contextlib import contextmanager
from typing import Iterator

from langgraph.checkpoint.base import BaseCheckpointSaver
from langgraph.checkpoint.memory import InMemorySaver
from langgraph.graph import END, START, StateGraph

from . import nodes
from .state import AgentState

# ----------------------------------------------------------------------------- quy tắc rẽ nhánh


def after_diagnose(s: AgentState) -> str:
    return "propose" if s.get("diagnosis") else "escalate"


def after_propose(s: AgentState) -> str:
    if s.get("outcome") == "no_issue":
        return END
    if s.get("escalate_reason"):
        return "escalate"
    if s.get("preview"):
        return "approval"
    return "propose"                  # đề xuất sai mẫu hoặc bị chặn ở preview: thử lại (propose tự đếm lượt)


def after_approval(s: AgentState) -> str:
    return {"approve": "apply", "feedback": "propose"}.get(s.get("decision"), END)


def after_apply(s: AgentState) -> str:
    if s.get("apply_ok"):
        return "verify"
    return "escalate" if s.get("escalate_reason") else "propose"


def after_verify(s: AgentState) -> str:
    if s.get("outcome") == "fixed":
        return END
    return "escalate" if s.get("escalate_reason") else "propose"


# ----------------------------------------------------------------------------- lắp graph


def build_graph() -> StateGraph:
    g = StateGraph(AgentState)
    for name in ("route", "diagnose", "propose", "approval", "apply", "verify", "escalate"):
        g.add_node(name, getattr(nodes, name))
    g.add_edge(START, "route")
    g.add_edge("route", "diagnose")
    g.add_conditional_edges("diagnose", after_diagnose, ["propose", "escalate"])
    g.add_conditional_edges("propose", after_propose, ["approval", "propose", "escalate", END])
    g.add_conditional_edges("approval", after_approval, ["apply", "propose", END])
    g.add_conditional_edges("apply", after_apply, ["verify", "propose", "escalate"])
    g.add_conditional_edges("verify", after_verify, ["propose", "escalate", END])
    g.add_edge("escalate", END)
    return g


def build_app(checkpointer: BaseCheckpointSaver | None = None):
    """Graph đã compile. Không truyền checkpointer thì dùng InMemorySaver (mất khi tắt tiến trình)."""
    return build_graph().compile(checkpointer=checkpointer or InMemorySaver())


@contextmanager
def make_checkpointer() -> Iterator[BaseCheckpointSaver]:
    """Có DATABASE_URL → PostgresSaver (hồ sơ sống qua restart). Không có → InMemorySaver (dev, test)."""
    url = os.environ.get("DATABASE_URL")
    if not url:
        yield InMemorySaver()
        return
    from langgraph.checkpoint.postgres import PostgresSaver   # chỉ import khi cần, test không phụ thuộc psycopg
    with PostgresSaver.from_conn_string(url) as saver:
        saver.setup()                                         # tạo bảng checkpoint lần đầu, các lần sau không làm gì
        yield saver
