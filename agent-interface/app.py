"""AI SRE Agent — Streamlit Dashboard Interface.

Run locally in mock mode (default):
    DASHBOARD_MOCK=1 streamlit run app.py

Run against live FastAPI agent-backend:
    DASHBOARD_MOCK=0 AGENT_BACKEND_URL=http://localhost:8000 streamlit run app.py
"""

from __future__ import annotations

import uuid
from datetime import datetime

import streamlit as st

from client import (
    BackendClient,
    LiveBackendClient,
    MockClientAdapter,
    get_backend_url,
    is_mock_enabled,
)
from components import (
    inject_styles,
    render_assistant_message,
    render_kpi_cards,
    render_pod_table,
    render_streaming_assistant,
)
from mock_backend import MockBackend
from schemas import AgentResponse, PodInfo, UsageStats

st.set_page_config(
    page_title="AI SRE Agent",
    page_icon="🩺",
    layout="wide",
    initial_sidebar_state="expanded",
)


def _new_thread_id() -> str:
    return f"u1-{uuid.uuid4().hex[:8]}"


def _init_state() -> None:
    if "client" not in st.session_state:
        if is_mock_enabled():
            st.session_state.client = MockClientAdapter(MockBackend())
        else:
            st.session_state.client = LiveBackendClient(get_backend_url())

    if "thread_id" not in st.session_state:
        st.session_state.thread_id = _new_thread_id()

    if "messages" not in st.session_state:
        st.session_state.messages = []  # list[dict]

    if "awaiting_approval" not in st.session_state:
        st.session_state.awaiting_approval = False

    if "session_usage" not in st.session_state:
        st.session_state.session_usage = UsageStats()

    if "namespace" not in st.session_state:
        st.session_state.namespace = "demo"

    if "refresh_interval" not in st.session_state:
        st.session_state.refresh_interval = 3

    if "pending_action" not in st.session_state:
        st.session_state.pending_action = None


def _reset_chat() -> None:
    st.session_state.thread_id = _new_thread_id()
    st.session_state.messages = []
    st.session_state.awaiting_approval = False
    st.session_state.session_usage = UsageStats()
    st.session_state.pending_action = None


def _queue_query(prompt: str, namespace: str) -> None:
    st.session_state.messages.append({"role": "user", "content": prompt})
    st.session_state.pending_action = {
        "type": "query",
        "prompt": prompt,
        "namespace": namespace,
    }


def _queue_decision(action: str, feedback: str | None = None) -> None:
    if action == "feedback" and feedback:
        st.session_state.messages.append({"role": "user", "content": feedback})
    st.session_state.pending_action = {
        "type": "decision",
        "action": action,
        "feedback": feedback,
    }


def _run_pending_stream(client: BackendClient, pending: dict) -> None:
    if pending["type"] == "query":
        label = "Agent đang điều tra cluster..."
        events = client.query_stream(
            thread_id=st.session_state.thread_id,
            prompt=pending["prompt"],
            namespace=pending["namespace"],
        )
    else:
        label = "Agent đang xử lý quyết định..."
        events = client.decide_stream(
            thread_id=st.session_state.thread_id,
            action=pending["action"],
            feedback=pending.get("feedback"),
        )

    try:
        resp = render_streaming_assistant(events, label=label)
    except Exception as exc:
        resp = AgentResponse(
            thread_id=st.session_state.thread_id,
            status="error",
            message=f"Lỗi kết nối backend: {exc}",
        )
        render_assistant_message(resp)

    st.session_state.messages.append({"role": "assistant", "response": resp})
    st.session_state.awaiting_approval = resp.status == "awaiting_approval"
    st.session_state.session_usage.add(resp.usage)


def _build_heal_prompt(pod: PodInfo) -> str:
    return (
        f"Pod {pod.name} in namespace {pod.namespace} is unhealthy "
        f"(status: {pod.status}). Investigate the root cause and fix it."
    )


def render_sidebar(client: BackendClient) -> tuple[str, int]:
    with st.sidebar:
        st.subheader("Cluster")
        namespaces = client.list_namespaces()
        if st.session_state.namespace not in namespaces and namespaces:
            st.session_state.namespace = namespaces[0]

        namespace = st.selectbox(
            "Namespace",
            options=namespaces,
            index=namespaces.index(st.session_state.namespace)
            if st.session_state.namespace in namespaces
            else 0,
            key="ns_select",
        )
        st.session_state.namespace = namespace

        refresh_sec = st.slider(
            "Tự làm mới (giây)",
            min_value=0,
            max_value=30,
            value=st.session_state.refresh_interval,
            help="Đặt 0 để tắt tự làm mới danh sách pod.",
        )
        st.session_state.refresh_interval = refresh_sec

        st.divider()
        st.subheader("Tạo ca lỗi để demo")
        scenarios = client.list_scenarios()
        scenario_map = {s.label: s.key for s in scenarios}
        selected_label = st.selectbox(
            "Loại",
            options=list(scenario_map.keys()),
            key="scenario_select",
        )

        if st.button("Tạo pod", use_container_width=True):
            try:
                created = client.inject_fault(namespace, scenario_map[selected_label])
                st.toast(f"Đã tạo pod lỗi `{created.name}` trong `{namespace}`")
                st.rerun()
            except Exception as exc:
                st.error(f"Không tạo được pod: {exc}")

        if st.button(f"Dọn dẹp `{namespace}`", use_container_width=True):
            try:
                removed = client.cleanup_namespace(namespace)
                st.toast(f"Đã dọn {removed} pod lỗi trong `{namespace}`")
                st.rerun()
            except Exception as exc:
                st.error(f"Lỗi dọn dẹp: {exc}")

        st.divider()
        if st.button("Phiên chat mới", use_container_width=True):
            _reset_chat()
            st.rerun()

        st.caption(f"Thread: `{st.session_state.thread_id}`")

        usage: UsageStats = st.session_state.session_usage
        if usage.total_tokens > 0:
            st.caption(
                f"Phiên hiện tại: **{usage.total_tokens:,}** tokens · "
                f"**${usage.cost_usd:.4f}**"
            )

        st.caption(client.cluster_mode_label)
        if not client.is_mock:
            st.caption(f"Backend: `{get_backend_url()}`")

    return namespace, refresh_sec


def render_cluster_panel(client: BackendClient, namespace: str, refresh_sec: int) -> None:
    run_every = f"{refresh_sec}s" if refresh_sec > 0 else None

    @st.fragment(run_every=run_every)
    def _pod_section() -> None:
        try:
            pods = client.list_pods(namespace)
        except Exception as exc:
            st.error(f"Không lấy được danh sách pod từ backend: {exc}")
            return

        render_kpi_cards(pods)
        heal_target = render_pod_table(pods)

        now_str = datetime.now().strftime("%H:%M:%S")
        refresh_note = (
            f"tự làm mới mỗi {refresh_sec}s"
            if refresh_sec > 0
            else "tắt tự làm mới"
        )
        st.caption(f"Cập nhật lúc {now_str} · {refresh_note}")

        if heal_target is not None:
            prompt = _build_heal_prompt(heal_target)
            _queue_query(prompt, namespace)
            st.rerun(scope="app")

    _pod_section()


def render_chat_panel(client: BackendClient, namespace: str) -> None:
    st.subheader("Chat với agent")

    pending = st.session_state.pending_action

    chat_box = st.container(height=440, border=True)
    with chat_box:
        if not st.session_state.messages and not pending:
            st.caption(
                "Bấm nút **Heal** ở một pod lỗi bên trái, hoặc nhập yêu cầu bên dưới "
                "(ví dụ: `fix the pending pod in namespace demo`)."
            )
        for msg in st.session_state.messages:
            if msg["role"] == "user":
                with st.chat_message("user"):
                    st.write(msg["content"])
            else:
                with st.chat_message("assistant"):
                    render_assistant_message(msg["response"])

        if pending is not None:
            st.session_state.pending_action = None
            with st.chat_message("assistant"):
                _run_pending_stream(client, pending)
            st.rerun()

    if st.session_state.awaiting_approval:
        c_approve, c_reject = st.columns(2, gap="small")
        if c_approve.button(
            "✅ Duyệt và áp dụng",
            type="primary",
            use_container_width=True,
        ):
            _queue_decision("approve")
            st.rerun()

        if c_reject.button("❌ Từ chối", use_container_width=True):
            _queue_decision("reject")
            st.rerun()

        with st.form("feedback_form", clear_on_submit=True, border=False):
            alt_instruction = st.text_input(
                "Hoặc hướng dẫn agent làm cách khác",
                placeholder="ví dụ: đừng sửa node, hãy sửa Deployment",
            )
            submitted = st.form_submit_button(
                "Gửi hướng dẫn lại",
                use_container_width=True,
            )
            if submitted and alt_instruction.strip():
                _queue_decision("feedback", feedback=alt_instruction.strip())
                st.rerun()
    else:
        user_prompt = st.chat_input(
            f"Nhập yêu cầu cho namespace {namespace}..."
        )
        if user_prompt and user_prompt.strip():
            _queue_query(user_prompt.strip(), namespace)
            st.rerun()


def main() -> None:
    _init_state()
    inject_styles()

    client: BackendClient = st.session_state.client
    namespace, refresh_sec = render_sidebar(client)

    st.title("🩺 AI SRE Agent")
    st.markdown(
        '<div class="sre-subtitle">'
        "Kubernetes self-healing · LangGraph agent · Issue classifier + Router · Human-in-the-loop"
        "</div>",
        unsafe_allow_html=True,
    )

    col_cluster, col_chat = st.columns([1.35, 1.0], gap="large")
    with col_cluster:
        render_cluster_panel(client, namespace, refresh_sec)
    with col_chat:
        render_chat_panel(client, namespace)


if __name__ == "__main__":
    main()
