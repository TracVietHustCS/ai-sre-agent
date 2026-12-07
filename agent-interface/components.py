"""Reusable Streamlit UI components and styling for the AI SRE Agent dashboard."""

from __future__ import annotations

import html

import streamlit as st

from schemas import AgentResponse, AIContext, PodInfo, UsageStats

CUSTOM_CSS = """
<style>
.block-container {
    padding-top: 1.5rem;
    padding-bottom: 1.5rem;
    max-width: 1480px;
}
.sre-subtitle {
    color: #59636e;
    font-size: 0.9rem;
    margin-top: -0.5rem;
    margin-bottom: 1.1rem;
}
.kpi-card {
    background: #f6f7f9;
    border: 1px solid #eceef2;
    border-radius: 12px;
    padding: 0.8rem 1rem;
    margin-bottom: 0.9rem;
}
.kpi-label {
    font-size: 0.84rem;
    color: #59636e;
    display: flex;
    align-items: center;
    gap: 0.35rem;
    margin-bottom: 0.25rem;
}
.kpi-value {
    font-size: 1.85rem;
    font-weight: 600;
    color: #1f2328;
    line-height: 1.15;
}
.dot {
    display: inline-block;
    width: 11px;
    height: 11px;
    border-radius: 50%;
    flex-shrink: 0;
}
.dot-running { background-color: #6ab04c; }
.dot-pending { background-color: #f0b429; }
.dot-error { background-color: #e5484d; }

.pod-header {
    color: #6e7781;
    font-size: 0.8rem;
    font-weight: 500;
    padding-bottom: 0.35rem;
    border-bottom: 1px solid #eef0f4;
    margin-bottom: 0.35rem;
}
.pod-name {
    font-family: ui-monospace, SFMono-Regular, Menlo, monospace;
    font-size: 0.86rem;
    font-weight: 600;
    color: #1f2328;
    display: inline-flex;
    align-items: center;
    gap: 0.45rem;
}
.status-running { color: #1a7f37; font-size: 0.88rem; font-weight: 500; }
.status-pending { color: #9a6700; font-size: 0.88rem; font-weight: 500; }
.status-error   { color: #cf222e; font-size: 0.88rem; font-weight: 500; }

.pod-meta {
    color: #424a53;
    font-size: 0.88rem;
    white-space: nowrap;
}

.badge-row {
    display: flex;
    flex-wrap: wrap;
    gap: 0.35rem;
    margin-bottom: 0.55rem;
}
.ai-badge {
    display: inline-flex;
    align-items: center;
    gap: 0.25rem;
    padding: 0.16rem 0.5rem;
    border-radius: 999px;
    font-size: 0.74rem;
    font-weight: 600;
    line-height: 1.3;
    border: 1px solid transparent;
}
.badge-classifier {
    background: #f3e8ff;
    color: #6b21a8;
    border-color: #e9d5ff;
}
.badge-router {
    background: #e0f2fe;
    color: #075985;
    border-color: #bae6fd;
}
.badge-critic-ok {
    background: #dcfce7;
    color: #166534;
    border-color: #bbf7d0;
}
.badge-critic-rev {
    background: #fef3c7;
    color: #92400e;
    border-color: #fde68a;
}
.badge-usage {
    background: #f1f5f9;
    color: #475569;
    border-color: #e2e8f0;
}
</style>
"""


def inject_styles() -> None:
    st.markdown(CUSTOM_CSS, unsafe_allow_html=True)


def render_kpi_cards(pods: list[PodInfo]) -> None:
    total = len(pods)
    running = sum(1 for p in pods if p.health == "running")
    pending = sum(1 for p in pods if p.health == "pending")
    errors = sum(1 for p in pods if p.health == "error")

    cols = st.columns(4, gap="small")
    cards = [
        ("Tổng số pod", total, None),
        ("Đang chạy", running, "dot-running"),
        ("Đang chờ", pending, "dot-pending"),
        ("Đang lỗi", errors, "dot-error"),
    ]
    for col, (label, value, dot_cls) in zip(cols, cards):
        dot_html = f'<span class="dot {dot_cls}"></span>' if dot_cls else ""
        col.markdown(
            f"""
            <div class="kpi-card">
                <div class="kpi-label">{dot_html}{html.escape(label)}</div>
                <div class="kpi-value">{value}</div>
            </div>
            """,
            unsafe_allow_html=True,
        )


def render_pod_table(pods: list[PodInfo]) -> PodInfo | None:
    """Render the pod list and return the pod whose Heal button was clicked (if any)."""
    if not pods:
        st.info("Namespace này hiện chưa có pod nào.")
        return None

    h_pod, h_status, h_ready, h_age, h_act = st.columns([2.5, 1.9, 0.9, 0.65, 0.95])
    h_pod.markdown('<div class="pod-header">Pod</div>', unsafe_allow_html=True)
    h_status.markdown('<div class="pod-header">Trạng thái</div>', unsafe_allow_html=True)
    h_ready.markdown('<div class="pod-header">Ready</div>', unsafe_allow_html=True)
    h_age.markdown('<div class="pod-header">Tuổi</div>', unsafe_allow_html=True)
    h_act.markdown('<div class="pod-header">&nbsp;</div>', unsafe_allow_html=True)

    heal_target: PodInfo | None = None
    for pod in pods:
        c_pod, c_status, c_ready, c_age, c_act = st.columns(
            [2.5, 1.9, 0.9, 0.65, 0.95],
            vertical_alignment="center",
        )
        dot_cls = f"dot-{pod.health}"
        status_cls = f"status-{pod.health}"
        restarts_str = f" ↻{pod.restarts}" if pod.restarts > 0 else ""

        c_pod.markdown(
            f'<div class="pod-name"><span class="dot {dot_cls}"></span>'
            f"{html.escape(pod.name)}</div>",
            unsafe_allow_html=True,
        )
        c_status.markdown(
            f'<div class="{status_cls}">{html.escape(pod.status)}</div>',
            unsafe_allow_html=True,
        )
        c_ready.markdown(
            f'<div class="pod-meta">{html.escape(pod.ready)}{restarts_str}</div>',
            unsafe_allow_html=True,
        )
        c_age.markdown(
            f'<div class="pod-meta">{html.escape(pod.age)}</div>',
            unsafe_allow_html=True,
        )
        if pod.health != "running":
            if c_act.button(
                "Heal",
                key=f"heal_{pod.namespace}_{pod.name}",
                use_container_width=True,
            ):
                heal_target = pod
        else:
            c_act.write("")

    return heal_target


def render_ai_badges(ai_ctx: AIContext | None, usage: UsageStats | None) -> None:
    """Render compact badges for Classifier, Router, Critic, and Token/Cost."""
    badges: list[str] = []
    if ai_ctx:
        if ai_ctx.classifier_label:
            conf = (
                f" · {ai_ctx.classifier_confidence:.0%}"
                if ai_ctx.classifier_confidence is not None
                else ""
            )
            badges.append(
                f'<span class="ai-badge badge-classifier">'
                f"Classifier: {html.escape(ai_ctx.classifier_label)}{conf}</span>"
            )
        if ai_ctx.router_tier:
            badges.append(
                f'<span class="ai-badge badge-router">'
                f"Router: {html.escape(ai_ctx.router_tier)}</span>"
            )
        if ai_ctx.critic_status:
            cls = (
                "badge-critic-ok"
                if ai_ctx.critic_status == "approved"
                else "badge-critic-rev"
            )
            label = "Approved" if ai_ctx.critic_status == "approved" else "Revised"
            badges.append(
                f'<span class="ai-badge {cls}">Critic: {label}</span>'
            )

    if usage and usage.total_tokens > 0:
        badges.append(
            f'<span class="ai-badge badge-usage">'
            f"{usage.total_tokens:,} tok · ${usage.cost_usd:.4f}</span>"
        )

    if badges:
        st.markdown(
            f'<div class="badge-row">{"".join(badges)}</div>',
            unsafe_allow_html=True,
        )


def render_assistant_message(response: AgentResponse) -> None:
    """Render a single assistant turn with badges, steps expander, and proposal box."""
    render_ai_badges(response.ai_context, response.usage)

    if response.steps:
        with st.expander(f"Agent đã chạy {len(response.steps)} bước", expanded=False):
            for idx, step in enumerate(response.steps, start=1):
                meta_parts = [f"`{step.node}`"]
                if step.tool_name:
                    meta_parts.append(f"tool: `{step.tool_name}`")
                if step.duration_ms is not None:
                    meta_parts.append(f"{step.duration_ms}ms")
                st.markdown(f"**{idx}. {step.title}** ({' · '.join(meta_parts)})")
                st.caption(step.detail)

            if response.ai_context and response.ai_context.rag_sources:
                st.markdown("**Nguồn RAG (Qdrant):**")
                for src in response.ai_context.rag_sources:
                    st.markdown(f"- `{src}`")

    if response.message:
        st.markdown(f"**{response.message}**" if response.proposal else response.message)

    if response.proposal:
        body = (
            f"**Nguyên nhân:** {response.proposal.root_cause}\n\n"
            f"**Đề xuất:** {response.proposal.fix_summary}"
        )
        if response.proposal.action_preview:
            body += f"\n\n`{response.proposal.action_preview}`"
        st.info(body)
