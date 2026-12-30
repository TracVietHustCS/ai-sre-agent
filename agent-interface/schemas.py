"""Shared data models and API contract between agent-interface and agent-backend."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Literal

PodHealth = Literal["running", "pending", "error"]
DecisionAction = Literal["approve", "reject", "feedback"]


@dataclass
class PodInfo:
    name: str
    namespace: str
    status: str  # e.g. "Running", "CrashLoopBackOff · OOMKilled", "Unschedulable"
    health: PodHealth
    ready: str  # e.g. "1/1", "0/1"
    restarts: int
    age: str  # e.g. "24m", "5s"
    scenario_key: str | None = None


@dataclass
class ScenarioInfo:
    key: str
    label: str
    category: str  # Root-cause label from README (e.g. SCHEDULING_CONSTRAINT)
    description: str


@dataclass
class AgentStep:
    node: str  # e.g. "route", "diagnose", "propose", "critic", "apply", "verify"
    title: str
    detail: str
    tool_name: str | None = None
    duration_ms: int | None = None


@dataclass
class AIContext:
    classifier_label: str | None = None
    classifier_confidence: float | None = None
    router_tier: str | None = None  # "cheap" | "strong" | "cheap → strong"
    router_score: float | None = None
    confidence_margin: float | None = None
    risk_score: float | None = None
    model_strong_probability: float | None = None
    routing_method: str | None = None
    routing_reason: str | None = None
    critic_status: str | None = None  # "approved" | "revised" | None
    critic_note: str | None = None
    rag_sources: list[str] = field(default_factory=list)


@dataclass
class Proposal:
    root_cause: str
    fix_summary: str
    action_preview: str | None = None
    target_pod: str | None = None


@dataclass
class UsageStats:
    prompt_tokens: int = 0
    completion_tokens: int = 0
    total_tokens: int = 0
    cost_usd: float = 0.0

    def add(self, other: UsageStats) -> None:
        self.prompt_tokens += other.prompt_tokens
        self.completion_tokens += other.completion_tokens
        self.total_tokens += other.total_tokens
        self.cost_usd += other.cost_usd


@dataclass
class AgentResponse:
    thread_id: str
    status: Literal["awaiting_approval", "completed", "rejected", "error"]
    message: str
    steps: list[AgentStep] = field(default_factory=list)
    proposal: Proposal | None = None
    ai_context: AIContext = field(default_factory=AIContext)
    usage: UsageStats = field(default_factory=UsageStats)

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> AgentResponse:
        steps = [
            AgentStep(
                node=s.get("node", "agent"),
                title=s.get("title", ""),
                detail=s.get("detail", ""),
                tool_name=s.get("tool_name"),
                duration_ms=s.get("duration_ms"),
            )
            for s in data.get("steps", [])
        ]
        proposal_raw = data.get("proposal")
        proposal = (
            Proposal(
                root_cause=proposal_raw.get("root_cause", ""),
                fix_summary=proposal_raw.get("fix_summary", ""),
                action_preview=proposal_raw.get("action_preview"),
                target_pod=proposal_raw.get("target_pod"),
            )
            if proposal_raw
            else None
        )
        ctx_raw = data.get("ai_context") or {}
        ai_context = AIContext(
            confidence_margin=ctx_raw.get("confidence_margin"),
            risk_score=ctx_raw.get("risk_score"),
            model_strong_probability=ctx_raw.get("model_strong_probability"),
            routing_method=ctx_raw.get("routing_method"),
            routing_reason=ctx_raw.get("routing_reason"),
            classifier_label=ctx_raw.get("classifier_label"),
            classifier_confidence=ctx_raw.get("classifier_confidence"),
            router_tier=ctx_raw.get("router_tier"),
            router_score=ctx_raw.get("router_score"),
            critic_status=ctx_raw.get("critic_status"),
            critic_note=ctx_raw.get("critic_note"),
            rag_sources=list(ctx_raw.get("rag_sources", [])),
        )
        usage_raw = data.get("usage") or {}
        usage = UsageStats(
            prompt_tokens=int(usage_raw.get("prompt_tokens", 0)),
            completion_tokens=int(usage_raw.get("completion_tokens", 0)),
            total_tokens=int(usage_raw.get("total_tokens", 0)),
            cost_usd=float(usage_raw.get("cost_usd", 0.0)),
        )
        return cls(
            thread_id=data.get("thread_id", ""),
            status=data.get("status", "completed"),
            message=data.get("message", ""),
            steps=steps,
            proposal=proposal,
            ai_context=ai_context,
            usage=usage,
        )
