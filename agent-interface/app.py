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
)
from mock_backend import MockBackend
from schemas import AgentResponse, DecisionAction, PodInfo, UsageStats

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

    if "selected_pod" not in st.session_state:
        st.session_state.selected_pod = None

    if "refresh_interval" not in st.session_state:
        st.session_state.refresh_interval = 3


def _reset_chat() -> None:
    st.session_state.thread_id = _new_thread_id()
    st.session_state.messages = []
    st.session_state.awaiting_approval = False
    st.session_state.session_usage = UsageStats()
    st.session_state.selected_pod = None


def _submit_query(client: BackendClient, prompt: str, namespace: str) -> None:
    st.session_state.messages.append({"role": "user", "content": prompt})
    with st.spinner("Agent đang điều tra cluster..."):
        try:
            resp: AgentResponse = client.query(
                thread_id=st.session_state.thread_id,
                prompt=prompt,
                namespace=namespace,
            )
        except Exception as exc:
            resp = AgentResponse(
                thread_id=st.session_state.thread_id,
                status="error",
                message=f"Lỗi kết nối backend: {exc}",
            )
    st.session_state.messages.append({"role": "assistant", "response": resp})
    st.session_state.awaiting_approval = resp.status == "awaiting_approval"
    st.session_state.session_usage.add(resp.usage)


def _submit_decision(
    client: BackendClient,
    action: DecisionAction,
    feedback: str | None = None,
) -> None:
    if action == "feedback" and feedback:
        st.session_state.messages.append({"role": "user", "content": feedback})

    with st.spinner("Agent đang xử lý quyết định..."):
        try:
            resp: AgentResponse = client.decide(
                thread_id=st.session_state.thread_id,
                action=action,
                feedback=feedback,
            )
        except Exception as exc:
            resp = AgentResponse(
                thread_id=st.session_state.thread_id,
                status="error",
                message=f"Lỗi gửi quyết định tới backend: {exc}",
            )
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
        if client.is_mock:
            st.success("MOCK MODE · thao tác chỉ ảnh hưởng dữ liệu giả lập")
        st.subheader("Cluster")
        if not client.cluster_data_available:
            if getattr(client, "cluster_error", None):
                st.warning(
                    f"Kubernetes initialization failed ({client.cluster_error}); "
                    "the dashboard is continuing in backend-only mode."
                )
            st.info(
                "The FastAPI backend currently provides agent query/decision endpoints, "
                "not pod inventory, scenarios, fault injection, or cleanup."
            )
            namespace = st.text_input(
                "Namespace điều tra",
                value=st.session_state.namespace or "demo",
                key="api_namespace",
            ).strip()
            st.session_state.namespace = namespace
            refresh_sec = 0
        else:
            try:
                namespaces = client.list_namespaces()
            except Exception as exc:
                namespaces = []
                st.error(f"Không tải được namespace: {exc}")

            if namespaces:
                if st.session_state.namespace not in namespaces:
                    st.session_state.namespace = namespaces[0]
                if st.session_state.get("ns_select") not in namespaces:
                    st.session_state.ns_select = st.session_state.namespace
                namespace = st.selectbox(
                    "Namespace",
                    options=namespaces,
                    index=namespaces.index(st.session_state.namespace),
                    key="ns_select",
                )
                st.session_state.namespace = namespace
            else:
                namespace = ""
                st.session_state.namespace = ""
                st.info("Không có namespace để hiển thị.")

            refresh_sec = st.slider(
                "Tự làm mới (giây)",
                min_value=0,
                max_value=30,
                value=st.session_state.refresh_interval,
                help="Đặt 0 để tắt tự làm mới danh sách pod.",
            )
            st.session_state.refresh_interval = refresh_sec

            st.divider()
            st.subheader("Kịch bản demo")
            try:
                scenarios = client.list_scenarios()
            except Exception as exc:
                scenarios = []
                st.error(f"Không tải được kịch bản demo: {exc}")

            if scenarios and namespace:
                scenario_map = {s.label: s.key for s in scenarios}
                selected_label = st.selectbox(
                    "Loại lỗi",
                    options=list(scenario_map.keys()),
                    key="scenario_select",
                )
                create_label = "Tạo lỗi mô phỏng" if client.is_mock else "Tạo ca lỗi demo"
                if st.button(create_label, use_container_width=True):
                    try:
                        created = client.inject_fault(namespace, scenario_map[selected_label])
                        st.toast(f"Đã tạo `{created.name}` trong `{namespace}`")
                        st.rerun()
                    except Exception as exc:
                        st.error(f"Không tạo được ca lỗi demo: {exc}")
            else:
                st.info("Không có kịch bản demo khả dụng.")

            if namespace:
                cleanup_label = (
                    f"Reset lỗi mô phỏng trong `{namespace}`"
                    if client.is_mock
                    else f"Dọn dẹp `{namespace}`"
                )
                if st.button(cleanup_label, use_container_width=True):
                    try:
                        removed = client.cleanup_namespace(namespace)
                        st.toast(f"Đã dọn {removed} ca lỗi trong `{namespace}`")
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
    st.subheader("Tổng quan Pod")
    if not client.cluster_data_available:
        st.info(
            "Pod inventory is not exposed by the current FastAPI backend. "
            "Use the investigation chat with the namespace above, or enable Kubernetes access."
        )
        return
    if not namespace:
        st.info("Chọn namespace khả dụng để xem danh sách Pod.")
        return

    run_every = f"{refresh_sec}s" if refresh_sec > 0 else None

    @st.fragment(run_every=run_every)
    def _pod_section() -> None:
        with st.spinner(f"Đang tải Pod trong `{namespace}`..."):
            try:
                pods = client.list_pods(namespace)
            except Exception as exc:
                st.error(f"Không tải được Pod trong `{namespace}`: {exc}")
                return

        render_kpi_cards(pods)
        heal_target = render_pod_table(pods, st.session_state.selected_pod)

        now_str = datetime.now().strftime("%H:%M:%S")
        refresh_note = (
            f"tự làm mới mỗi {refresh_sec} giây"
            if refresh_sec > 0
            else "đã tắt tự làm mới"
        )
        st.caption(f"Cập nhật lúc {now_str} · {refresh_note}")

        if heal_target is not None:
            st.session_state.selected_pod = heal_target
            prompt = _build_heal_prompt(heal_target)
            _submit_query(client, prompt, namespace)
            st.rerun(scope="app")

    _pod_section()


def render_chat_panel(client: BackendClient, namespace: str) -> None:
    st.subheader("Điều tra sự cố")
    selected_pod: PodInfo | None = st.session_state.selected_pod
    if selected_pod is not None:
        st.info(
            f"Sự cố đang chọn: **{selected_pod.namespace}/{selected_pod.name}** · "
            f"{selected_pod.status}"
        )

    chat_box = st.container(height=520, border=True)
    with chat_box:
        if not st.session_state.messages:
            if client.cluster_data_available:
                st.caption(
                    "Bấm nút **Heal** ở một pod lỗi bên trái, hoặc nhập yêu cầu bên dưới "
                    "(ví dụ: `fix the pending pod in namespace demo`)."
                )
            else:
                st.caption(
                    "Nhập yêu cầu điều tra cho namespace đã chọn bên trái. "
                    "Kết quả và bằng chứng sẽ đến từ phản hồi thật của backend."
                )
        for msg in st.session_state.messages:
            if msg["role"] == "user":
                with st.chat_message("user"):
                    st.write(msg["content"])
            else:
                with st.chat_message("assistant"):
                    render_assistant_message(msg["response"], is_mock=client.is_mock)

    if st.session_state.awaiting_approval:
        if client.is_mock:
            st.warning(
                "Đây là mô phỏng. Duyệt chỉ cập nhật Pod giả lập trong bộ nhớ; "
                "không sửa hoặc triển khai thay đổi lên Kubernetes."
            )
        else:
            st.warning(
                "Duyệt sẽ gửi quyết định tới backend. Nếu backend đang kết nối cluster, "
                "backend có thể thực hiện remediation đã qua guards; hãy kiểm tra diff trước."
            )
        c_approve, c_reject = st.columns(2, gap="small")
        if c_approve.button(
            "✅ Mô phỏng duyệt" if client.is_mock else "✅ Duyệt và áp dụng",
            type="primary",
            use_container_width=True,
        ):
            _submit_decision(client, "approve")
            st.rerun()

        if c_reject.button("❌ Từ chối đề xuất", use_container_width=True):
            _submit_decision(client, "reject")
            st.rerun()

        with st.form("feedback_form", clear_on_submit=True, border=False):
            alt_instruction = st.text_input(
                "Hoặc yêu cầu agent điều chỉnh đề xuất",
                placeholder="Ví dụ: giữ node selector và sửa Deployment",
            )
            submitted = st.form_submit_button(
                "Gửi hướng dẫn lại",
                use_container_width=True,
            )
            if submitted and alt_instruction.strip():
                _submit_decision(client, "feedback", feedback=alt_instruction.strip())
                st.rerun()
    else:
        user_prompt = st.chat_input(
            f"Nhập yêu cầu cho namespace {namespace}..."
        )
        if user_prompt and user_prompt.strip():
            if not namespace:
                st.warning("Nhập namespace trước khi gửi yêu cầu.")
                return
            st.session_state.selected_pod = None
            _submit_query(client, user_prompt.strip(), namespace)
            st.rerun()


def main() -> None:
    _init_state()
    inject_styles()

    client: BackendClient = st.session_state.client
    namespace, refresh_sec = render_sidebar(client)

    st.title("🩺 AI SRE Agent")
    st.markdown(
        '<div class="sre-subtitle">'
        "Điều tra sự cố, xem bằng chứng, rồi quyết định có duyệt cách sửa được đề xuất hay không."
        "</div>",
        unsafe_allow_html=True,
    )
    if client.is_mock:
        st.info(
            "MOCK MODE: danh sách Pod, tạo lỗi và quyết định đều được mô phỏng trong bộ nhớ. "
            "Dashboard không truy cập hoặc thay đổi Kubernetes."
        )

    col_cluster, col_chat = st.columns([1.35, 1.0], gap="large")
    with col_cluster:
        render_cluster_panel(client, namespace, refresh_sec)
    with col_chat:
        render_chat_panel(client, namespace)


if __name__ == "__main__":
    main()
