"""Lớp kết nối Kubernetes dùng chung cho mọi tool.

Mọi tool đọc/ghi đều đi qua file này thay vì tự tạo client. Ba việc nó làm:
1. Kết nối cluster: ưu tiên in-cluster (khi agent chạy trong pod), không được thì kubeconfig.
2. Cấp các API client (CoreV1Api, AppsV1Api) đã khởi tạo sẵn, tạo một lần và dùng lại.
3. Biến lỗi của Kubernetes API thành một dòng text ngắn, dễ đọc cho LLM.
"""
from __future__ import annotations

import json
import logging
import threading

from kubernetes import client, config
from kubernetes.client.rest import ApiException

log = logging.getLogger(__name__)

# Namespace hệ thống: tool đọc vẫn xem được, tool ghi sẽ bị guards chặn.
SYSTEM_NAMESPACES = {"kube-system", "kube-public", "kube-node-lease"}

# Giới hạn độ dài text trả về cho LLM. Dài hơn sẽ bị cắt (xem truncate()).
MAX_CHARS = 4000


class KubeClients:
    """Giữ các API client. Khởi tạo lười (lazy): chỉ kết nối khi tool đầu tiên được gọi."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._loaded = False
        self.source = "none"           # "in-cluster" | "kubeconfig", để ghi log và debug
        self._core: client.CoreV1Api | None = None
        self._apps: client.AppsV1Api | None = None

    def _load(self) -> None:
        with self._lock:
            if self._loaded:
                return
            try:
                config.load_incluster_config()           # agent chạy trong pod → dùng ServiceAccount
                self.source = "in-cluster"
            except config.ConfigException:
                config.load_kube_config()                # chạy ngoài cluster → đọc ~/.kube/config
                self.source = "kubeconfig"
            self._core = client.CoreV1Api()
            self._apps = client.AppsV1Api()
            self._loaded = True
            log.info("kubernetes client ready (%s)", self.source)

    @property
    def core(self) -> client.CoreV1Api:
        self._load()
        return self._core

    @property
    def apps(self) -> client.AppsV1Api:
        self._load()
        return self._apps


kube = KubeClients()   # một instance dùng chung cho toàn tiến trình


def friendly_error(exc: Exception) -> str:
    """Biến exception thành một dòng text để LLM đọc và tự sửa cách gọi tool.

    LLM không cần stack trace; nó cần biết: lỗi gì, với object nào. Ví dụ:
      'Error 404 NotFound: pods "web-x" not found'
      'Error 403 Forbidden: cannot patch nodes (RBAC)'
    """
    if isinstance(exc, ApiException):
        reason = exc.reason or "ApiException"
        message = ""
        if exc.body:
            try:
                body = json.loads(exc.body)
                message = body.get("message", "")
            except (ValueError, AttributeError):
                message = str(exc.body)
        hint = " (RBAC: the agent's ServiceAccount lacks this permission)" if exc.status == 403 else ""
        return f"Error {exc.status} {reason}: {message or 'no details'}{hint}"
    return f"Error {type(exc).__name__}: {exc}"


def truncate(text: str, limit: int = MAX_CHARS) -> str:
    """Cắt text quá dài để không nuốt hết context window của LLM, có ghi chú đã cắt."""
    if len(text) <= limit:
        return text
    return text[:limit] + f"\n... [truncated, {len(text) - limit} more chars]"


def qty_to_str(value) -> str:
    """Hiển thị resource quantity (CPU/memory) ở dạng người đọc được, hoặc '-' nếu không có."""
    return str(value) if value else "-"
