"""API HTTP cho dashboard và anomaly detector. Chạy: uvicorn app.main:app --host 127.0.0.1 --port 8000

Hai endpoint bắt buộc theo hợp đồng của agent-interface (README của nó, mục "Hợp đồng API"):
  POST /api/query     {"thread_id", "query", "namespace"}            → chạy ca mới tới chỗ chờ duyệt hoặc kết thúc
  POST /api/decision  {"thread_id", "decision", "feedback"}          → chạy tiếp từ chỗ chờ duyệt
Cả hai trả AgentResponse (xem app/agent/parsing.py). Bảng pod của dashboard tự đọc kubeconfig, không qua đây.
  POST /api/alerts   nhận cảnh báo detector, trả thread_id ngay và chạy chẩn đoán nền.

Endpoint là hàm thường (def), FastAPI chạy chúng trong threadpool: graph gọi LLM và Kubernetes đồng bộ,
một request có thể kéo dài tới khoảng 100 giây (bước verify). Mỗi thread_id có khoá riêng để hai request
cùng một cuộc hội thoại (bấm Duyệt hai lần) không chạy chồng lên nhau.
"""
from __future__ import annotations

import logging
import hashlib
import json
import threading
from collections import defaultdict
from contextlib import asynccontextmanager
from datetime import datetime
from typing import Any, Iterator, Literal, Optional

from fastapi import BackgroundTasks, FastAPI
from fastapi.responses import StreamingResponse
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


class AlertRequest(BaseModel):
    source: str = Field(min_length=1, max_length=100)
    namespace: str = Field(min_length=1, max_length=253, pattern=r"^[a-z0-9]([-a-z0-9.]*[a-z0-9])?$")
    deployment: str = Field(min_length=1, max_length=253, pattern=r"^[a-z0-9]([-a-z0-9.]*[a-z0-9])?$")
    metric: str = Field(min_length=1, max_length=100)
    value: Optional[float] = None
    normal: Optional[float] = None
    started_at: datetime
    detail: dict[str, Any]
    snapshot: dict[str, Optional[float]]


@asynccontextmanager
async def lifespan(app: FastAPI):
    with make_checkpointer() as saver:                    # Postgres nếu có DATABASE_URL, không thì bộ nhớ
        app.state.graph = build_app(saver)
        log.info("graph ready (checkpointer: %s)", type(saver).__name__)
        yield


app = FastAPI(title="AI SRE Agent", lifespan=lifespan)

_locks: dict[str, threading.Lock] = defaultdict(threading.Lock)
_locks_guard = threading.Lock()
_alerts_in_progress: set[str] = set()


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


def _run_alert(thread_id: str, payload: dict) -> None:
    try:
        with _lock(thread_id):
            _run(thread_id, payload)
    finally:
        with _locks_guard:
            _alerts_in_progress.discard(thread_id)


@app.post("/api/alerts", status_code=202)
def receive_alert(alert: AlertRequest, background_tasks: BackgroundTasks) -> dict:
    identity = f"{alert.source}|{alert.namespace}|{alert.deployment}|{alert.started_at.isoformat()}"
    thread_id = "alert-" + hashlib.sha256(identity.encode()).hexdigest()[:24]
    with _locks_guard:
        if thread_id in _alerts_in_progress:
            return {"thread_id": thread_id, "status": "processing"}
        if app.state.graph.get_state(_config(thread_id)).values:
            return {"thread_id": thread_id, "status": "already_received"}
        _alerts_in_progress.add(thread_id)

    incident_text = json.dumps(alert.model_dump(mode="json"), ensure_ascii=False)
    payload = fresh_case(
        f"Investigate anomaly in deployment {alert.deployment}, metric {alert.metric}.",
        alert.namespace,
        alert.deployment,
        incident_text,
    )
    background_tasks.add_task(_run_alert, thread_id, payload)
    return {"thread_id": thread_id, "status": "accepted"}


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


def _sse(event: str, data: dict) -> str:
    return f"event: {event}\ndata: {json.dumps(data, ensure_ascii=False)}\n\n"


def _run_stream(thread_id: str, payload) -> Iterator[str]:
    """Stream từng bước (node update) qua SSE rồi phát AgentResponse đầy đủ ở sự kiện done."""
    with _lock(thread_id):
        graph, cfg = app.state.graph, _config(thread_id)
        before = graph.get_state(cfg).values
        n_steps, n_usage = len(before.get("steps") or []), len(before.get("usage_log") or [])
        error = None
        try:
            for chunk in graph.stream(payload, cfg, stream_mode="updates"):
                if not isinstance(chunk, dict):
                    continue
                for update in chunk.values():
                    if not isinstance(update, dict):
                        continue
                    for s in update.get("steps") or []:
                        yield _sse("step", s)
        except Exception as exc:  # noqa: BLE001
            log.exception("graph stream failed (thread %s)", thread_id)
            error = f"{type(exc).__name__}: {str(exc)[:300]}"
        snap = graph.get_state(cfg)
        values = snap.values
        resp = build_response(
            thread_id,
            values,
            snap.interrupts,
            (values.get("steps") or [])[n_steps:],
            (values.get("usage_log") or [])[n_usage:],
            error=error,
        )
        yield _sse("done", resp)


_SSE_HEADERS = {"Cache-Control": "no-cache", "X-Accel-Buffering": "no"}


@app.post("/api/query/stream")
def query_stream(req: QueryRequest) -> StreamingResponse:
    def _gen() -> Iterator[str]:
        with _lock(req.thread_id):
            snap = app.state.graph.get_state(_config(req.thread_id))
            if snap.interrupts:
                yield _sse(
                    "done",
                    build_response(
                        req.thread_id,
                        snap.values,
                        snap.interrupts,
                        [],
                        [],
                        note="Đang có một đề xuất chờ duyệt. Hãy Duyệt, Từ chối hoặc gửi góp ý trước.",
                    ),
                )
                return
        yield from _run_stream(
            req.thread_id,
            fresh_case(req.query, req.namespace, req.target_deployment, req.incident_text),
        )

    return StreamingResponse(_gen(), media_type="text/event-stream", headers=_SSE_HEADERS)


@app.post("/api/decision/stream")
def decision_stream(req: DecisionRequest) -> StreamingResponse:
    def _gen() -> Iterator[str]:
        with _lock(req.thread_id):
            snap = app.state.graph.get_state(_config(req.thread_id))
            if not snap.interrupts:
                yield _sse(
                    "done",
                    build_response(
                        req.thread_id,
                        snap.values,
                        [],
                        [],
                        [],
                        error="không có đề xuất nào đang chờ duyệt trong cuộc hội thoại này",
                    ),
                )
                return
        yield from _run_stream(
            req.thread_id,
            Command(resume={"decision": req.decision, "feedback": req.feedback}),
        )

    return StreamingResponse(_gen(), media_type="text/event-stream", headers=_SSE_HEADERS)


@app.get("/healthz")
def healthz() -> dict:
    return {"ok": True}
