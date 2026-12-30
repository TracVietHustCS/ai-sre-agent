"""Diagnosis judge: Gemini LLM-as-judge with offline --no-judge rule fallback."""

from __future__ import annotations

import json
import os
from typing import Any


def _extract_agent_text(response: dict[str, Any]) -> str:
    """Extract diagnosis text from AgentResponse (message + steps)."""
    parts = [response.get("message", "")]
    for st in response.get("steps") or []:
        if st.get("node") == "route":
            continue  # A classifier prediction is not the agent's final diagnosis.
        parts.append(f"{st.get('title', '')} {st.get('detail', '')}")
    return "\n".join(parts)


def judge_offline(response: dict[str, Any], expected: dict[str, Any]) -> tuple[int, str]:
    """Rule-based fallback: check agent_category or root_cause_keywords in response text."""
    text = _extract_agent_text(response).lower()
    agent_cat = (expected.get("agent_category") or expected.get("category") or "").lower()
    keywords = [str(k).lower() for k in expected.get("root_cause_keywords") or []]

    cat_hit = bool(agent_cat and agent_cat in text)
    kw_hits = [k for k in keywords if k in text]

    if cat_hit or len(kw_hits) >= 1:
        return 1, f"offline match (cat={cat_hit}, keywords={kw_hits})"
    return 0, f"offline mismatch (expected cat={agent_cat}, keywords={keywords})"


def judge_with_gemini(
    response: dict[str, Any],
    expected: dict[str, Any],
    model: str = "gemini-2.5-flash",
) -> tuple[int, str]:
    """Use Gemini API as an independent judge to score diagnosis_correct (0 or 1)."""
    api_key = os.environ.get("GEMINI_API_KEY")
    if not api_key:
        return judge_offline(response, expected)

    from google import genai  # lazy import so offline tests don't require google-genai

    client = genai.Client(api_key=api_key)
    agent_text = _extract_agent_text(response)[:6000]
    prompt = (
        "You are an SRE evaluator. Compare the agent's diagnosis against the expected ground truth.\n"
        f"Expected category: {expected.get('agent_category') or expected.get('category')}\n"
        f"Expected root cause keywords: {expected.get('root_cause_keywords')}\n\n"
        f"Agent output:\n{agent_text}\n\n"
        'Reply with JSON only: {"correct": 1 or 0, "reason": "one short sentence"}'
    )
    res = client.models.generate_content(model=model, contents=prompt)
    raw = (res.text or "").strip()
    try:
        # Strip optional markdown code fences
        cleaned = raw.removeprefix("```json").removeprefix("```").removesuffix("```").strip()
        data = json.loads(cleaned)
        return int(bool(data.get("correct", 0))), str(data.get("reason", ""))
    except Exception:
        return judge_offline(response, expected)


def judge_diagnosis(
    response: dict[str, Any],
    expected: dict[str, Any],
    *,
    no_judge: bool = False,
) -> tuple[int, str]:
    """Score diagnosis correctness (1 or 0) with optional offline mode."""
    if no_judge:
        return judge_offline(response, expected)
    return judge_with_gemini(response, expected)
