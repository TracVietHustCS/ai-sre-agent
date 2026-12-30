"""Hồ sơ của một ca (AgentState) và hai mẫu phiếu LLM phải điền (Diagnosis, Proposal).

AgentState đi qua mọi node: node nhận hồ sơ, đọc phần cần, trả về phần ghi thêm. LangGraph gộp phần ghi thêm vào hồ sơ và cất vào checkpointer (Postgres) sau mỗi node, nên graph dừng chờ người duyệt rồi chạy tiếp được.

Hai trường dùng reducer "cộng dồn" (operator.add): steps và usage_log. Node trả về list MỚI, LangGraph nối vào list cũ. Mọi trường khác: giá trị mới ghi đè giá trị cũ.
"""
from __future__ import annotations

import operator
from typing import Annotated, Any, Literal, Optional, TypedDict, Union

from pydantic import BaseModel, ConfigDict, Field, field_validator

from app.tools.write import (
    CreateConfigMapArgs,
    PatchPodTemplateArgs,
    RolloutRestartArgs,
    RolloutUndoArgs,
)

# Nhãn loại lỗi: đúng bộ nhãn agent-interface đang dùng (kube_cluster.py), thêm OTHER cho lỗi ngoài 6 loại.
Category = Literal[
    "SCHEDULING_CONSTRAINT",     # Pending: nodeSelector, taint, affinity, thiếu tài nguyên
    "OOM_KILLED",                # container bị kill vì vượt memory limit
    "IMAGE_NOT_FOUND",           # ImagePullBackOff / ErrImagePull
    "MISSING_CONFIG",            # thiếu ConfigMap/Secret/key → CreateContainerConfigError
    "APP_DEPENDENCY_FAILURE",    # app crash vì phụ thuộc (DB, API ngoài) không tới được
    "HEALTHY",                   # không có lỗi
    "OTHER",
]

WriteAction = Literal["rollout_undo", "patch_pod_template", "rollout_restart", "create_configmap"]
Outcome = Literal["fixed", "no_issue", "escalated", "rejected", "error"]


class _Strict(BaseModel):
    model_config = ConfigDict(extra="forbid")


class Diagnosis(_Strict):
    """Phiếu chẩn đoán. LLM điền từ bằng chứng đã thu được, code đọc để rẽ nhánh."""
    category: Category
    target_deployment: Optional[str] = Field(
        description="Deployment name only as a plain string (e.g. 'echo', not an object), if any."
    )
    target_pod: Optional[str] = Field(
        description="Exact name of the failing pod as a plain string, if any."
    )
    root_cause: str = Field(description="One sentence.")
    evidence: list[str] = Field(description="Lines copied verbatim from tool output that prove the root cause.")
    fixable_in_cluster: bool = Field(
        description="True only if a change to a Deployment or ConfigMap in this namespace can fix it. "
                    "False for external dependencies, missing credentials, node/infra problems, application bugs."
    )
    confidence: float = Field(ge=0, le=1)

    @field_validator("target_deployment", "target_pod", mode="before")
    @classmethod
    def _coerce_resource_name(cls, v: Any) -> Any:
        """Coerce a {name, namespace} dict from an LLM into its plain string name."""
        if isinstance(v, dict):
            name = v.get("name") or v.get("deployment") or v.get("pod")
            return str(name) if name else None
        return v


class Proposal(_Strict):
    """Phiếu đề xuất sửa. Không có ô rollback: cách hoàn tác do code ghi (write.py), không do LLM viết."""
    action: Union[WriteAction, Literal["escalate"]] = Field(
        description="One write tool, or 'escalate' when no allowed tool can safely fix the problem."
    )
    tool_args: Optional[
        Union[PatchPodTemplateArgs, RolloutUndoArgs, RolloutRestartArgs, CreateConfigMapArgs]
    ] = Field(
        description="Arguments for the chosen tool, exactly matching its schema. Null when action is 'escalate'."
    )
    summary: str = Field(description="One sentence for the human approver: what will change and why.")
    risk: Literal["low", "medium", "high"]
    values_are_guesses: bool = Field(
        description="True if any value (ConfigMap data, image tag, limits) is guessed rather than taken from evidence."
    )


class AgentState(TypedDict, total=False):
    # ---- đầu vào (main.py ghi)
    query: str
    namespace: str
    target_deployment: Optional[str]
    incident_text: str
    # ---- route
    classifier_label: Optional[str]
    classifier_confidence: Optional[float]
    router_tier: str                       # "cheap" | "strong"
    router_score: Optional[float]
    confidence_margin: Optional[float]
    risk_score: Optional[float]
    model_strong_probability: Optional[float]
    routing_method: Optional[str]
    routing_reason: Optional[str]
    # ---- diagnose
    transcript: list[str]                  # bằng chứng dạng text (tool call + kết quả)
    diagnosis: Optional[dict]              # Diagnosis.model_dump()
    # ---- propose
    proposal: Optional[dict]               # Proposal.model_dump(mode="json")
    preview: Optional[dict]                # WriteResult (status previewed) dạng dict: có diff
    propose_tries: int                     # số lần propose liên tiếp chưa ra được đề xuất hợp lệ
    # ---- approval
    decision: Optional[str]                # approve | reject | feedback
    feedback: Optional[str]
    # ---- apply / verify
    apply_ok: bool                         # lần apply gần nhất có thành công không
    last_write: Optional[dict]             # WriteResult (status applied) dạng dict: có rollback
    applied_at: Optional[str]              # thời điểm áp dụng (ISO, UTC)
    verify_result: Optional[dict]          # {"ok": bool, "reason": str, "checks": [...]}
    attempts: int                          # số lần đã áp dụng thật
    failures: list[str]                    # lý do bị chặn / lỗi / verify fail, gửi lại cho propose
    # ---- kết thúc
    escalate_reason: Optional[str]
    escalation: Optional[dict]
    outcome: Optional[Outcome]
    # ---- cộng dồn qua cả cuộc hội thoại (main.py cắt phần mới của mỗi request)
    steps: Annotated[list[dict[str, Any]], operator.add]
    usage_log: Annotated[list[dict[str, Any]], operator.add]


def fresh_case(query: str, namespace: str, target_deployment: Optional[str] = None, incident_text: str = "") -> dict:
    """Giá trị đầu vào cho một ca mới: đặt lại mọi trường của ca trước trên cùng thread."""
    return {
        "query": query, "namespace": namespace,
        "target_deployment": target_deployment, "incident_text": incident_text,
        "confidence_margin": None, "risk_score": None, "model_strong_probability": None,
        "routing_method": None, "routing_reason": None,
        "classifier_label": None, "classifier_confidence": None, "router_tier": "strong", "router_score": None,
        "transcript": [], "diagnosis": None, "proposal": None, "preview": None, "propose_tries": 0,
        "decision": None, "feedback": None, "apply_ok": False, "last_write": None, "applied_at": None,
        "verify_result": None,
        "attempts": 0, "failures": [], "escalate_reason": None, "escalation": None, "outcome": None,
    }
