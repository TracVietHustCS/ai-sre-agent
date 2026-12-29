"""Stateful in-memory mock backend for local UI development (DASHBOARD_MOCK=1)."""

from __future__ import annotations

import random
import string
from datetime import datetime, timedelta

from schemas import (
    AgentResponse,
    AgentStep,
    AIContext,
    DecisionAction,
    PodInfo,
    Proposal,
    ScenarioInfo,
    UsageStats,
)

SCENARIOS: list[ScenarioInfo] = [
    ScenarioInfo(
        key="02-pending",
        label="Pending: nodeSelector không khớp node",
        category="SCHEDULING_CONSTRAINT",
        description="Pod yêu cầu label node không tồn tại trong cluster.",
    ),
    ScenarioInfo(
        key="03-oom-killed",
        label="OOMKilled: vượt memory limit 48Mi",
        category="OOM_KILLED",
        description="Container bị Linux OOM killer dừng với exit code 137.",
    ),
    ScenarioInfo(
        key="04-image-pull",
        label="ImagePullBackOff: sai tag image",
        category="IMAGE_NOT_FOUND",
        description="Kubelet không thể pull image vì tag không tồn tại.",
    ),
    ScenarioInfo(
        key="07-missing-config",
        label="CreateContainerConfigError: thiếu ConfigMap",
        category="MISSING_CONFIG",
        description="Pod mount ConfigMap app-config chưa được tạo trong namespace.",
    ),
    ScenarioInfo(
        key="11-probe-fail",
        label="CrashLoopBackOff: livenessProbe sai path",
        category="PROBE_FAILURE",
        description="Liveness probe trả về HTTP 404 khiến kubelet restart liên tục.",
    ),
]

SCENARIO_META: dict[str, dict] = {
    "02-pending": {
        "prefix": "orders",
        "status": "Unschedulable",
        "health": "error",
        "restarts": 0,
        "classifier_label": "SCHEDULING_CONSTRAINT",
        "classifier_confidence": 0.96,
        "router_tier": "cheap → strong",
        "router_score": 0.87,
        "root_cause": (
            "Scheduler không tìm thấy node phù hợp: 0/1 nodes are available "
            "(1 node(s) didn't match Pod's node affinity/selector `disktype=ssd-nvme`)."
        ),
        "fix_summary": "Xoá trường `spec.template.spec.nodeSelector` không khớp trên Deployment.",
        "action_preview": "patch_deployment(namespace='{ns}', name='{deploy}', remove=['nodeSelector'])",
        "rag_sources": [
            "runbooks/scheduling-constraints.md",
            "k8s-docs/debug-running-pod.md#pod-stays-pending",
        ],
    },
    "03-oom-killed": {
        "prefix": "auth",
        "status": "CrashLoopBackOff · OOMKilled",
        "health": "error",
        "restarts": 4,
        "classifier_label": "OOM_KILLED",
        "classifier_confidence": 0.94,
        "router_tier": "cheap → strong",
        "router_score": 0.91,
        "root_cause": (
            "Container bị kill vì vượt memory limit 48Mi "
            "(Last State: OOMKilled, exit code 137)."
        ),
        "fix_summary": "Tăng memory limit của Deployment lên 256Mi.",
        "action_preview": "patch_deployment_resources(namespace='{ns}', name='{deploy}', memory_limit='256Mi')",
        "rag_sources": [
            "runbooks/oom-killed-remediation.md",
            "memory/past-case-auth-oom-2026.json",
        ],
    },
    "04-image-pull": {
        "prefix": "catalog",
        "status": "ImagePullBackOff",
        "health": "error",
        "restarts": 0,
        "classifier_label": "IMAGE_NOT_FOUND",
        "classifier_confidence": 0.98,
        "router_tier": "cheap",
        "router_score": 0.95,
        "root_cause": (
            "Kubelet không pull được image `nginx:1.27.notreal`: "
            "manifest unknown (tag không tồn tại trên registry)."
        ),
        "fix_summary": "Cập nhật image tag trên Deployment về bản ổn định `nginx:1.27-alpine`.",
        "action_preview": "patch_deployment_image(namespace='{ns}', name='{deploy}', image='nginx:1.27-alpine')",
        "rag_sources": [
            "runbooks/image-pull-backoff.md",
            "k8s-docs/debug-running-pod.md#image-pull",
        ],
    },
    "07-missing-config": {
        "prefix": "billing",
        "status": "CreateContainerConfigError",
        "health": "error",
        "restarts": 0,
        "classifier_label": "MISSING_CONFIG",
        "classifier_confidence": 0.93,
        "router_tier": "cheap → strong",
        "router_score": 0.84,
        "root_cause": (
            "Pod tham chiếu tới ConfigMap `app-config` qua envFrom/volume "
            "nhưng ConfigMap không tồn tại trong namespace."
        ),
        "fix_summary": "Tạo ConfigMap `app-config` với cấu hình mặc định trong namespace rồi rollout restart.",
        "action_preview": "create_configmap(namespace='{ns}', name='app-config', data={{'LOG_LEVEL': 'info'}})",
        "rag_sources": [
            "runbooks/missing-configmap-secret.md",
            "k8s-docs/configure-pod-configmap.md",
        ],
    },
    "11-probe-fail": {
        "prefix": "gateway",
        "status": "CrashLoopBackOff · ProbeFailed",
        "health": "error",
        "restarts": 6,
        "classifier_label": "PROBE_FAILURE",
        "classifier_confidence": 0.89,
        "router_tier": "strong",
        "router_score": 0.62,
        "root_cause": (
            "Liveness probe gọi HTTP GET `/healthz-v2` nhận mã 404 Not Found "
            "liên tiếp 3 lần, khiến kubelet restart container."
        ),
        "fix_summary": "Sửa `livenessProbe.httpGet.path` trên Deployment về `/healthz`.",
        "action_preview": "patch_deployment_probe(namespace='{ns}', name='{deploy}', path='/healthz')",
        "rag_sources": [
            "runbooks/liveness-readiness-probes.md",
            "k8s-docs/configure-liveness-readiness-startup-probes.md",
        ],
    },
}


def _rand_suffix(length: int = 5) -> str:
    return "".join(random.choices(string.ascii_lowercase + string.digits, k=length))


def _format_age(created_at: datetime) -> str:
    delta = max(timedelta(seconds=1), datetime.now() - created_at)
    secs = int(delta.total_seconds())
    if secs < 60:
        return f"{secs}s"
    mins = secs // 60
    if mins < 60:
        return f"{mins}m"
    return f"{mins // 60}h"


class MockBackend:
    """In-memory simulation of K8s cluster + LangGraph SRE Agent."""

    def __init__(self) -> None:
        self._namespaces = ["demo", "default", "payments"]
        self._pods: dict[str, list[tuple[PodInfo, datetime]]] = {}
        self._pending_threads: dict[str, dict] = {}
        self._init_cluster()

    def _init_cluster(self) -> None:
        now = datetime.now()
        self._pods["demo"] = [
            (
                PodInfo(
                    name="auth-438c-w5gxn-1cvrf",
                    namespace="demo",
                    status="CrashLoopBackOff · OOMKilled",
                    health="error",
                    ready="0/1",
                    restarts=4,
                    age="24m",
                    scenario_key="03-oom-killed",
                ),
                now - timedelta(minutes=24),
            ),
            (
                PodInfo(
                    name="orders-hngz-5alwk-dcdbz",
                    namespace="demo",
                    status="Unschedulable",
                    health="error",
                    ready="0/1",
                    restarts=0,
                    age="33m",
                    scenario_key="02-pending",
                ),
                now - timedelta(minutes=33),
            ),
            (
                PodInfo(
                    name="api-gb5e-i484q-e7pdc",
                    namespace="demo",
                    status="Running",
                    health="running",
                    ready="1/1",
                    restarts=0,
                    age="35m",
                ),
                now - timedelta(minutes=35),
            ),
            (
                PodInfo(
                    name="api-w5zp-7buw6-8suxu",
                    namespace="demo",
                    status="Running",
                    health="running",
                    ready="1/1",
                    restarts=0,
                    age="5s",
                ),
                now - timedelta(seconds=5),
            ),
            (
                PodInfo(
                    name="web-inr3-576ip-9a2kh",
                    namespace="demo",
                    status="Running",
                    health="running",
                    ready="1/1",
                    restarts=0,
                    age="15m",
                ),
                now - timedelta(minutes=15),
            ),
            (
                PodInfo(
                    name="web-vubn-cc82c-jq339",
                    namespace="demo",
                    status="Running",
                    health="running",
                    ready="1/1",
                    restarts=0,
                    age="40m",
                ),
                now - timedelta(minutes=40),
            ),
        ]
        self._pods["default"] = [
            (
                PodInfo(
                    name="nginx-ingress-7d9f8-k2m1p",
                    namespace="default",
                    status="Running",
                    health="running",
                    ready="1/1",
                    restarts=0,
                    age="2h",
                ),
                now - timedelta(hours=2),
            ),
        ]
        self._pods["payments"] = [
            (
                PodInfo(
                    name="checkout-5f8d-9x1ab-p0q2r",
                    namespace="payments",
                    status="Running",
                    health="running",
                    ready="1/1",
                    restarts=0,
                    age="1h",
                ),
                now - timedelta(hours=1),
            ),
        ]

    def list_namespaces(self) -> list[str]:
        return list(self._namespaces)

    def list_scenarios(self) -> list[ScenarioInfo]:
        return list(SCENARIOS)

    def list_pods(self, namespace: str) -> list[PodInfo]:
        items = self._pods.get(namespace, [])
        refreshed: list[PodInfo] = []
        for pod, created_at in items:
            pod.age = _format_age(created_at)
            refreshed.append(pod)
        # Keep unhealthy pods on top, just like the reference dashboard
        order = {"error": 0, "pending": 1, "running": 2}
        refreshed.sort(key=lambda p: order.get(p.health, 3))
        return refreshed

    def inject_fault(self, namespace: str, scenario_key: str) -> PodInfo:
        meta = SCENARIO_META.get(scenario_key, SCENARIO_META["02-pending"])
        pod_name = f"{meta['prefix']}-{_rand_suffix(4)}-{_rand_suffix(5)}-{_rand_suffix(5)}"
        pod = PodInfo(
            name=pod_name,
            namespace=namespace,
            status=meta["status"],
            health=meta["health"],
            ready="0/1",
            restarts=meta["restarts"],
            age="1s",
            scenario_key=scenario_key,
        )
        self._pods.setdefault(namespace, []).insert(0, (pod, datetime.now()))
        return pod

    def cleanup_namespace(self, namespace: str) -> int:
        items = self._pods.get(namespace, [])
        kept = [(p, ts) for p, ts in items if p.health == "running"]
        removed = len(items) - len(kept)
        self._pods[namespace] = kept
        return removed

    def _find_target_pod(self, prompt: str, namespace: str) -> PodInfo | None:
        pods = self.list_pods(namespace)
        prompt_lower = prompt.lower()
        for pod in pods:
            if pod.name.lower() in prompt_lower:
                return pod
        for pod in pods:
            if pod.health != "running":
                return pod
        return None

    def query(self, thread_id: str, prompt: str, namespace: str) -> AgentResponse:
        target = self._find_target_pod(prompt, namespace)
        if target is None:
            return AgentResponse(
                thread_id=thread_id,
                status="completed",
                message=(
                    f"Không phát hiện pod lỗi nào trong namespace `{namespace}`. "
                    "Tất cả pod hiện đang ở trạng thái Running."
                ),
                steps=[
                    AgentStep(
                        node="route",
                        title="Kiểm tra nhanh cluster",
                        detail=f"Liệt kê pod trong namespace `{namespace}`: toàn bộ healthy.",
                        tool_name="list_pods",
                        duration_ms=42,
                    )
                ],
                ai_context=AIContext(router_tier="cheap", router_score=0.99),
                usage=UsageStats(
                    prompt_tokens=320,
                    completion_tokens=64,
                    total_tokens=384,
                    cost_usd=0.0002,
                ),
            )

        scenario_key = target.scenario_key or "03-oom-killed"
        meta = SCENARIO_META.get(scenario_key, SCENARIO_META["03-oom-killed"])
        deploy_name = target.name.split("-")[0]

        steps = [
            AgentStep(
                node="route",
                title="Route: Issue Classifier + ML Router",
                detail=(
                    f"Classifier dự đoán `{meta['classifier_label']}` "
                    f"(confidence {meta['classifier_confidence']:.0%}). "
                    f"Router chọn tier `{meta['router_tier']}` (score {meta['router_score']:.2f})."
                ),
                tool_name="classify_issue",
                duration_ms=38,
            ),
            AgentStep(
                node="diagnose",
                title=f"Diagnose: đọc describe & events của {target.name}",
                detail=f"Gọi `describe_pod` và `get_events` trong namespace `{namespace}`. {meta['root_cause']}",
                tool_name="describe_pod",
                duration_ms=420,
            ),
            AgentStep(
                node="propose",
                title="Propose fix: tra cứu RAG trên Qdrant",
                detail=(
                    f"Tìm thấy {len(meta['rag_sources'])} tài liệu liên quan: "
                    + ", ".join(f"`{s}`" for s in meta["rag_sources"])
                    + f". Đề xuất: {meta['fix_summary']}"
                ),
                tool_name="retrieve_runbooks",
                duration_ms=510,
            ),
            AgentStep(
                node="critic",
                title="Critic: kiểm duyệt đề xuất sửa",
                detail=(
                    "Critic xác nhận bằng chứng khớp nguyên nhân gốc, "
                    "thao tác nằm trong phạm vi an toàn của `guards.py`."
                ),
                tool_name="critic_review",
                duration_ms=390,
            ),
        ]

        proposal = Proposal(
            root_cause=meta["root_cause"],
            fix_summary=meta["fix_summary"],
            action_preview=meta["action_preview"].format(ns=namespace, deploy=deploy_name),
            target_pod=target.name,
        )

        ai_context = AIContext(
            classifier_label=meta["classifier_label"],
            classifier_confidence=meta["classifier_confidence"],
            router_tier=meta["router_tier"],
            router_score=meta["router_score"],
            critic_status="approved",
            critic_note="Đề xuất an toàn và khớp bằng chứng từ events/describe.",
            rag_sources=list(meta["rag_sources"]),
        )

        usage = UsageStats(
            prompt_tokens=1420,
            completion_tokens=410,
            total_tokens=1830,
            cost_usd=0.0014,
        )

        self._pending_threads[thread_id] = {
            "namespace": namespace,
            "pod_name": target.name,
            "scenario_key": scenario_key,
            "proposal": proposal,
            "ai_context": ai_context,
        }

        return AgentResponse(
            thread_id=thread_id,
            status="awaiting_approval",
            message="Đề xuất sửa, đang chờ duyệt:",
            steps=steps,
            proposal=proposal,
            ai_context=ai_context,
            usage=usage,
        )

    def decide(
        self,
        thread_id: str,
        action: DecisionAction,
        feedback: str | None = None,
    ) -> AgentResponse:
        pending = self._pending_threads.get(thread_id)
        if not pending:
            return AgentResponse(
                thread_id=thread_id,
                status="error",
                message="Không tìm thấy đề xuất đang chờ duyệt cho phiên này.",
            )

        namespace = pending["namespace"]
        pod_name = pending["pod_name"]
        ai_context: AIContext = pending["ai_context"]
        proposal: Proposal = pending["proposal"]

        if action == "reject":
            self._pending_threads.pop(thread_id, None)
            return AgentResponse(
                thread_id=thread_id,
                status="rejected",
                message=(
                    f"Đã từ chối đề xuất sửa cho `{pod_name}`. "
                    "Cluster không bị thay đổi."
                ),
                steps=[
                    AgentStep(
                        node="approval",
                        title="Người dùng từ chối đề xuất",
                        detail="Kết thúc checkpoint LangGraph mà không gọi write tool.",
                        duration_ms=10,
                    )
                ],
                ai_context=ai_context,
                usage=UsageStats(),
            )

        if action == "feedback":
            note = (feedback or "").strip()
            revised_proposal = Proposal(
                root_cause=proposal.root_cause,
                fix_summary=f"{proposal.fix_summary} (Điều chỉnh theo yêu cầu: {note})",
                action_preview=proposal.action_preview,
                target_pod=pod_name,
            )
            revised_ctx = AIContext(
                classifier_label=ai_context.classifier_label,
                classifier_confidence=ai_context.classifier_confidence,
                router_tier="strong",
                router_score=ai_context.router_score,
                critic_status="revised",
                critic_note=f"Đã cập nhật đề xuất theo hướng dẫn người dùng: {note}",
                rag_sources=ai_context.rag_sources,
            )
            pending["proposal"] = revised_proposal
            pending["ai_context"] = revised_ctx
            return AgentResponse(
                thread_id=thread_id,
                status="awaiting_approval",
                message="Đã cập nhật đề xuất theo hướng dẫn của bạn, đang chờ duyệt:",
                steps=[
                    AgentStep(
                        node="propose",
                        title="Propose fix: lập lại phương án (model strong)",
                        detail=f"Áp dụng ràng buộc từ người dùng: \"{note}\".",
                        tool_name="retrieve_runbooks",
                        duration_ms=480,
                    ),
                    AgentStep(
                        node="critic",
                        title="Critic: kiểm duyệt phương án mới",
                        detail="Phương án mới hợp lệ và tuân thủ guardrails.",
                        tool_name="critic_review",
                        duration_ms=340,
                    ),
                ],
                proposal=revised_proposal,
                ai_context=revised_ctx,
                usage=UsageStats(
                    prompt_tokens=980,
                    completion_tokens=290,
                    total_tokens=1270,
                    cost_usd=0.0021,
                ),
            )

        # action == "approve"
        self._pending_threads.pop(thread_id, None)
        for idx, (pod, _) in enumerate(self._pods.get(namespace, [])):
            if pod.name == pod_name:
                healed = PodInfo(
                    name=pod.name,
                    namespace=namespace,
                    status="Running",
                    health="running",
                    ready="1/1",
                    restarts=0,
                    age="2s",
                    scenario_key=None,
                )
                self._pods[namespace][idx] = (healed, datetime.now())
                break

        return AgentResponse(
            thread_id=thread_id,
            status="completed",
            message=(
                f"Mô phỏng đã cập nhật `{pod_name}` thành **Running (1/1)**. "
                "Đây chỉ là trạng thái giả lập trong bộ nhớ; Kubernetes không bị thay đổi."
            ),
            steps=[
                AgentStep(
                    node="apply",
                    title="Apply (mô phỏng): cập nhật trạng thái Pod giả lập",
                    detail=(
                        f"Mô phỏng thao tác `{proposal.action_preview}` trong MockBackend. "
                        "Không gọi write tool hoặc Kubernetes API."
                    ),
                    tool_name=None,
                    duration_ms=610,
                ),
                AgentStep(
                    node="verify",
                    title="Verify (mô phỏng): kiểm tra Pod giả lập",
                    detail=f"MockBackend báo `{pod_name}` Ready 1/1 (Running). Không đọc cluster thật.",
                    tool_name=None,
                    duration_ms=280,
                ),
            ],
            ai_context=ai_context,
            usage=UsageStats(
                prompt_tokens=740,
                completion_tokens=210,
                total_tokens=950,
                cost_usd=0.0011,
            ),
        )
