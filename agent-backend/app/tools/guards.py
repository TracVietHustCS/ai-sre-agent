"""Luật cứng cho mọi thao tác ghi. Chạy SAU khi người đã duyệt, TRƯỚC khi gọi Kubernetes.

Ý tưởng: file này là CHÍNH SÁCH ("được làm gì"), write.py là CƠ CHẾ ("làm thế nào").
- Không gọi API, không đọc cluster: chỉ nhìn tham số rồi trả Verdict(ok, reason). Nhờ vậy test
  được hết mà không cần cluster, và đọc một file là biết agent bị giới hạn những gì.
- Hình dạng tham số (có những trường nào, kiểu gì) đã do schema Pydantic trong write.py lo. Ở đây
  chỉ kiểm tra GIÁ TRỊ: namespace nào, bao nhiêu RAM, image tag gì, ConfigMap to cỡ nào.
- Mặc định là chặn: namespace không có trong danh sách trắng thì không được ghi.
"""
from __future__ import annotations

import os
import re
from dataclasses import dataclass
from typing import TYPE_CHECKING

from kubernetes.utils import parse_quantity

if TYPE_CHECKING:   # chỉ để gợi ý kiểu, tránh import vòng với write.py
    from .write import ContainerPatch, TemplatePatch

# ----------------------------------------------------------------------------- giới hạn

MAX_MEMORY = parse_quantity("2Gi")
MAX_CPU = parse_quantity("2")
CM_MAX_KEYS = 20
CM_MAX_BYTES = 4096
MAX_CMD_ITEMS = 20
MAX_CMD_ITEM_LEN = 500
MAX_PROBE_SECONDS = 600

# Tên kiểu DNS-1123 của Kubernetes (tên ConfigMap, Deployment...)
_DNS1123 = re.compile(r"^[a-z0-9]([-a-z0-9]*[a-z0-9])?(\.[a-z0-9]([-a-z0-9]*[a-z0-9])?)*$")
_CM_KEY = re.compile(r"^[-._a-zA-Z0-9]+$")
_ENV_NAME = re.compile(r"^[A-Za-z_][A-Za-z0-9_.-]*$")
_LABEL_KEY = re.compile(r"^([a-z0-9.-]+/)?[A-Za-z0-9]([A-Za-z0-9_.-]*[A-Za-z0-9])?$")

# Agent không được tự đặt giá trị cho biến trông như bí mật: nó chỉ có thể đoán, mà đoán mật khẩu là sai.
_SECRET_LIKE = re.compile(r"PASSWORD|PASSWD|TOKEN|SECRET|API_?KEY|PRIVATE_?KEY|CREDENTIAL", re.I)


def allowed_namespaces() -> set[str]:
    """Danh sách trắng namespace được ghi. Đọc mỗi lần gọi để đổi được qua biến môi trường."""
    raw = os.environ.get("AGENT_WRITE_NAMESPACES", "demo")
    return {x.strip() for x in raw.split(",") if x.strip()}


def protected_deployments() -> set[str]:
    """Deployment không bao giờ được sửa, mặc định là chính agent và dashboard."""
    raw = os.environ.get("AGENT_PROTECTED_DEPLOYMENTS", "agent-backend,sre-dashboard")
    return {x.strip() for x in raw.split(",") if x.strip()}


@dataclass(frozen=True)
class Verdict:
    ok: bool
    reason: str = ""


ALLOW = Verdict(True)


def _block(reason: str) -> Verdict:
    return Verdict(False, reason)


# ----------------------------------------------------------------------------- điểm vào duy nhất

def check(tool_name: str, args) -> Verdict:
    """Kiểm tra một thao tác ghi. args là model Pydantic đã qua schema của write.py."""
    v = check_namespace(args.namespace)
    if not v.ok:
        return v
    deployment = getattr(args, "deployment", None)
    if deployment and deployment in protected_deployments():
        return _block(f"deployment {deployment!r} is protected (the agent may not modify itself or the dashboard)")

    if tool_name == "patch_pod_template":
        return _check_template_patch(args.patch)
    if tool_name == "create_configmap":
        return _check_configmap(args.name, args.data)
    if tool_name == "rollout_undo":
        if args.to_revision is not None and args.to_revision < 1:
            return _block("to_revision must be >= 1")
        return ALLOW
    if tool_name == "rollout_restart":
        return ALLOW
    return _block(f"no guard rules defined for {tool_name!r}")   # tool mới mà quên viết luật → chặn


def check_namespace(namespace: str) -> Verdict:
    allowed = allowed_namespaces()
    if namespace not in allowed:
        return _block(f"namespace {namespace!r} is not writable (allowed: {', '.join(sorted(allowed))})")
    return ALLOW


# ----------------------------------------------------------------------------- patch_pod_template

def _check_template_patch(p: "TemplatePatch") -> Verdict:
    if not p.containers and p.nodeSelector is None and not p.clearNodeSelector and p.tolerations is None:
        return _block("patch is empty: nothing to change")
    if p.clearNodeSelector and p.nodeSelector is not None:
        return _block("use either clearNodeSelector or nodeSelector, not both")

    for name, c in p.containers.items():
        v = _check_container(name, c)
        if not v.ok:
            return v

    for key in (p.nodeSelector or {}):
        if not _LABEL_KEY.match(key) or len(key) > 253:
            return _block(f"invalid nodeSelector key {key!r}")

    for t in p.tolerations or []:
        if t.operator == "Exists" and t.value:
            return _block("toleration with operator Exists must not have a value")
        if t.operator == "Equal" and not t.key:
            return _block("toleration with operator Equal needs a key")
    return ALLOW


def _check_container(name: str, c: "ContainerPatch") -> Verdict:
    if c.image is not None:
        v = _check_image(c.image)
        if not v.ok:
            return v

    if c.resources is not None:
        for section_name in ("limits", "requests"):
            section = getattr(c.resources, section_name)
            if section is None:
                continue
            for res, raw, cap in (("memory", section.memory, MAX_MEMORY), ("cpu", section.cpu, MAX_CPU)):
                if raw is None:
                    continue
                try:
                    q = parse_quantity(raw)
                except ValueError:
                    return _block(f"{name}: {section_name}.{res}={raw!r} is not a valid Kubernetes quantity")
                if q <= 0:
                    return _block(f"{name}: {section_name}.{res} must be > 0")
                if q > cap:
                    return _block(f"{name}: {section_name}.{res}={raw} exceeds the cap of {_fmt_cap(res)}")
        lim, req = c.resources.limits, c.resources.requests
        if lim and req:
            for res in ("memory", "cpu"):
                lv, rv = getattr(lim, res), getattr(req, res)
                if lv and rv and parse_quantity(rv) > parse_quantity(lv):
                    return _block(f"{name}: requests.{res} ({rv}) is larger than limits.{res} ({lv})")

    for e in c.env or []:
        if not _ENV_NAME.match(e.name):
            return _block(f"{name}: invalid env name {e.name!r}")
        if _SECRET_LIKE.search(e.name):
            return _block(f"{name}: env {e.name!r} looks like a secret; the agent must not set secret values")

    for field in ("command", "args"):
        items = getattr(c, field)
        if items is None:
            continue
        if len(items) > MAX_CMD_ITEMS or any(len(x) > MAX_CMD_ITEM_LEN for x in items):
            return _block(f"{name}: {field} is too long")

    for probe_name in ("livenessProbe", "readinessProbe", "startupProbe"):
        probe = getattr(c, probe_name)
        if probe is None:
            continue
        if (probe.httpGet is None) == (probe.tcpSocket is None):
            return _block(f"{name}: {probe_name} needs exactly one of httpGet or tcpSocket")
        port = (probe.httpGet or probe.tcpSocket).port
        if isinstance(port, int) and not 1 <= port <= 65535:
            return _block(f"{name}: {probe_name} port {port} is out of range")
        for f in ("initialDelaySeconds", "periodSeconds", "timeoutSeconds", "failureThreshold"):
            val = getattr(probe, f)
            if val is not None and not 0 <= val <= MAX_PROBE_SECONDS:
                return _block(f"{name}: {probe_name}.{f}={val} is out of range 0..{MAX_PROBE_SECONDS}")
    return ALLOW


def _check_image(image: str) -> Verdict:
    """Image phải ghim phiên bản: có tag cụ thể (khác latest) hoặc digest @sha256."""
    if "@sha256:" in image:
        return ALLOW
    last = image.rsplit("/", 1)[-1]          # bỏ phần registry/đường dẫn, vì registry có thể có ":port"
    if ":" not in last:
        return _block(f"image {image!r} has no tag; pin a specific version")
    tag = last.split(":", 1)[1]
    if not tag or tag == "latest":
        return _block(f"image {image!r} uses tag {tag or '(empty)'!r}; pin a specific version")
    return ALLOW


def _fmt_cap(res: str) -> str:
    return "2Gi" if res == "memory" else "2 CPU"


# ----------------------------------------------------------------------------- create_configmap

def _check_configmap(name: str, data: dict[str, str]) -> Verdict:
    if not _DNS1123.match(name) or len(name) > 253:
        return _block(f"invalid ConfigMap name {name!r}")
    if not data:
        return _block("ConfigMap data is empty")
    if len(data) > CM_MAX_KEYS:
        return _block(f"ConfigMap has {len(data)} keys, max is {CM_MAX_KEYS}")
    size = sum(len(k.encode()) + len(v.encode()) for k, v in data.items())
    if size > CM_MAX_BYTES:
        return _block(f"ConfigMap is {size} bytes, max is {CM_MAX_BYTES}")
    for k in data:
        if not _CM_KEY.match(k):
            return _block(f"invalid ConfigMap key {k!r}")
        if _SECRET_LIKE.search(k):
            return _block(f"key {k!r} looks like a secret; secrets must not be put in a ConfigMap by the agent")
    return ALLOW
