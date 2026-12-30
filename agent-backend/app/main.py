"""API HTTP cho agent-interface (dashboard). Chạy: uvicorn app.main:app --host 127.0.0.1 --port 8000

Hai endpoint bắt buộc theo hợp đồng của agent-interface (README của nó, mục "Hợp đồng API"):
  POST /api/query     {"thread_id", "query", "namespace"}            → chạy ca mới tới chỗ chờ duyệt hoặc kết thúc
  POST /api/decision  {"thread_id", "decision", "feedback"}          → chạy tiếp từ chỗ chờ duyệt
Cả hai trả AgentResponse (xem app/agent/parsing.py). Bảng pod của dashboard tự đọc kubeconfig, không qua đây.

Endpoint là hàm thường (def), FastAPI chạy chúng trong threadpool: graph gọi LLM và Kubernetes đồng bộ,
một request có thể kéo dài tới khoảng 100 giây (bước verify). Mỗi thread_id có khoá riêng để hai request
cùng một cuộc hội thoại (bấm Duyệt hai lần) không chạy chồng lên nhau.
"""
from __future__ import annotations

import logging
import threading
from collections import defaultdict
from contextlib import asynccontextmanager
from typing import Literal, Optional

from fastapi import FastAPI
from langgraph.types import Command
from pydantic import BaseModel, Field

from app.agent.graph import build_app, make_checkpointer
from app.agent.parsing import build_response
from app.agent.state import fresh_case

log = logging.getLogger("agent")
logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")


class QueryRequest(BaseModel):
    thread_id: str = Field(min_length=1)
    query: str = Field(min_length=1)
    namespace: str = "demo"
    target_deployment: Optional[str] = Field(default=None, min_length=1, max_length=253, pattern=r"^[a-z0-9]([-a-z0-9.]*[a-z0-9])?$")
    incident_text: str = Field(default="", max_length=24000)


class DecisionRequest(BaseModel):
    thread_id: str = Field(min_length=1)
    decision: Literal["approve", "reject", "feedback"]
    feedback: Optional[str] = None


@asynccontextmanager
async def lifespan(app: FastAPI):
    with make_checkpointer() as saver:                    # Postgres nếu có DATABASE_URL, không thì bộ nhớ
        app.state.graph = build_app(saver)
        log.info("graph ready (checkpointer: %s)", type(saver).__name__)
        yield


app = FastAPI(title="AI SRE Agent", lifespan=lifespan)

_locks: dict[str, threading.Lock] = defaultdict(threading.Lock)
_locks_guard = threading.Lock()


def _lock(thread_id: str) -> threading.Lock:
    with _locks_guard:
        return _locks[thread_id]


def _config(thread_id: str) -> dict:
    return {"configurable": {"thread_id": thread_id}, "recursion_limit": 60}


def _run(thread_id: str, payload) -> dict:
    """Chạy graph tới khi dừng (interrupt hoặc END), trả AgentResponse chỉ gồm các bước MỚI của lần chạy này."""
    graph, cfg = app.state.graph, _config(thread_id)
    before = graph.get_state(cfg).values
    n_steps, n_usage = len(before.get("steps") or []), len(before.get("usage_log") or [])
    error = None
    try:
        graph.invoke(payload, cfg)
    except Exception as exc:  # noqa: BLE001  - lỗi LLM/cluster: trả status error, không lộ stack trace
        log.exception("graph run failed (thread %s)", thread_id)
        error = f"{type(exc).__name__}: {str(exc)[:300]}"
    snap = graph.get_state(cfg)
    values = snap.values
    return build_response(
        thread_id,
        values,
        snap.interrupts,
        (values.get("steps") or [])[n_steps:],
        (values.get("usage_log") or [])[n_usage:],
        error=error,
    )


@app.post("/api/query")
def query(req: QueryRequest) -> dict:
    with _lock(req.thread_id):
        snap = app.state.graph.get_state(_config(req.thread_id))
        if snap.interrupts:          # đang có đề xuất chờ duyệt: không mở ca mới đè lên
            return build_response(
                req.thread_id,
                snap.values,
                snap.interrupts,
                [],
                [],
                note="Đang có một đề xuất chờ duyệt. Hãy Duyệt, Từ chối hoặc gửi góp ý trước.",
            )
        return _run(req.thread_id, fresh_case(req.query, req.namespace, req.target_deployment, req.incident_text))


@app.post("/api/decision")
def decision(req: DecisionRequest) -> dict:
    with _lock(req.thread_id):
        snap = app.state.graph.get_state(_config(req.thread_id))
        if not snap.interrupts:
            return build_response(
                req.thread_id,
                snap.values,
                [],
                [],
                [],
                error="không có đề xuất nào đang chờ duyệt trong cuộc hội thoại này",
            )
        return _run(req.thread_id, Command(resume={"decision": req.decision, "feedback": req.feedback}))


@app.get("/healthz")
def healthz() -> dict:
    return {"ok": True}
