"""Dịch hồ sơ của graph thành AgentResponse đúng hợp đồng với agent-interface (agent-interface/schemas.py).

Tách khỏi main.py để test được mà không cần FastAPI, và để graph không phụ thuộc gì vào giao diện.
"""
from __future__ import annotations

import json
from typing import Any, Iterable, Optional

from app.infra.llm import estimate_cost

STATUS_BY_OUTCOME = {"fixed": "completed", "no_issue": "completed", "rejected": "rejected", "escalated": "escalated"}


def _usage(entries: Iterable[dict]) -> dict:
    prompt = completion = 0
    cost = 0.0
    for e in entries:
        prompt += e.get("input", 0)
        completion += e.get("output", 0)
        cost += estimate_cost(e.get("tier", ""), e.get("input", 0), e.get("output", 0))
    return {
        "prompt_tokens": prompt,
        "completion_tokens": completion,
        "total_tokens": prompt + completion,
        "cost_usd": round(cost, 6),
    }


def _router_tier(values: dict) -> Optional[str]:
    """'cheap', 'strong', hoặc 'cheap → strong' khi lần thử lại được nâng hạng."""
    first = next((e.get("tier") for e in values.get("usage_log") or [] if e.get("node") == "diagnose"), None)
    last = values.get("router_tier")
    if first and last and first != last:
        return f"{first} → {last}"
    return last or first


def _ai_context(values: dict) -> dict:
    return {
        "classifier_label": values.get("classifier_label"),
        "classifier_confidence": values.get("classifier_confidence"),
        "router_tier": _router_tier(values),
        "router_score": values.get("router_score"),
        "confidence_margin": values.get("confidence_margin"),
        "risk_score": values.get("risk_score"),
        "model_strong_probability": values.get("model_strong_probability"),
        "routing_method": values.get("routing_method"),
        "routing_reason": values.get("routing_reason"),
        "critic_status": None,          # mốc 2
        "critic_note": None,
        "rag_sources": [],              # mốc 2
    }


def _proposal_card(values: dict) -> dict:
    d, p, pv = values.get("diagnosis") or {}, values.get("proposal") or {}, values.get("preview") or {}
    summary = p.get("summary", "")
    if p.get("values_are_guesses"):
        summary += " (Lưu ý: một số giá trị do agent đoán, hãy kiểm tra trước khi duyệt.)"
    call = f"{p.get('action')}({json.dumps(p.get('tool_args') or {}, ensure_ascii=False)})"
    return {
        "root_cause": d.get("root_cause", ""),
        "fix_summary": summary,
        "action_preview": f"{call}\n\n{pv.get('diff', '')}".strip(),
        "target_pod": d.get("target_pod") or d.get("target_deployment"),
    }


def _message(status: str, values: dict, note: Optional[str]) -> str:
    d = values.get("diagnosis") or {}
    if note:
        return note
    if status == "awaiting_approval":
        return (
            f"Chẩn đoán ({d.get('category', '?')}): {d.get('root_cause', '')}\n\n"
            f"Đề xuất: {(values.get('proposal') or {}).get('summary', '')}\n\n"
            "Xem diff rồi chọn Duyệt, Từ chối, hoặc gửi góp ý."
        )
    outcome = values.get("outcome")
    if outcome == "fixed":
        return (
            f"Đã sửa và kiểm tra xong. {d.get('root_cause', '')}\n\n"
            f"Kiểm tra: {(values.get('verify_result') or {}).get('reason', '')}"
        )
    if outcome == "no_issue":
        return f"Không thấy lỗi. {d.get('root_cause', '')}"
    if outcome == "rejected":
        return "Đã huỷ đề xuất. Không có thay đổi nào trên cluster."
    if outcome == "escalated":
        e = values.get("escalation") or {}
        lines = [f"**Escalated:** cần người xử lý. {e.get('reason', '')}"]
        if e.get("root_cause"):
            lines.append(f"Nguyên nhân: {e['root_cause']}")
        if e.get("evidence"):
            lines.append("Bằng chứng:\n" + "\n".join(f"- {x}" for x in e["evidence"][:3]))
        if e.get("tried"):
            lines.append("Đã thử:\n" + "\n".join(f"- {x}" for x in e["tried"]))
        if e.get("suggestion"):
            lines.append(f"Gợi ý (chưa kiểm chứng): {e['suggestion']}")
        return "\n\n".join(lines)
    return "Agent dừng mà không có kết luận."


def build_response(
    thread_id: str,
    values: dict,
    interrupts: Iterable[Any],
    new_steps: list[dict],
    new_usage: list[dict],
    *,
    note: Optional[str] = None,
    error: Optional[str] = None,
) -> dict:
    if error:
        status = "error"
    elif list(interrupts or []):
        status = "awaiting_approval"
    else:
        status = STATUS_BY_OUTCOME.get(values.get("outcome") or "", "error")
    return {
        "thread_id": thread_id,
        "status": status,
        "message": f"Agent gặp lỗi: {error}" if error else _message(status, values, note),
        "steps": new_steps,
        "proposal": _proposal_card(values) if status == "awaiting_approval" else None,
        "ai_context": _ai_context(values),
        "usage": _usage(new_usage),
    }
