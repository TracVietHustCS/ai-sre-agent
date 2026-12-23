"""Apply, wait, capture evidence, verify stability, and clean up Kubernetes scenarios."""

from __future__ import annotations

import subprocess
import time
from pathlib import Path
from typing import Any

CLEANUP_KINDS = "deploy,svc,cm,secret,pvc,netpol,role,rolebinding,sa"
CLEANUP_LABELS = ("created-by=sre-eval", "created-by=ai-sre-agent")


def _run_kubectl(args: list[str], *, check: bool = True) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        ["kubectl", *args],
        capture_output=True,
        text=True,
        check=check,
    )


def apply_manifest(manifest_path: Path) -> None:
    """Apply a YAML manifest to the cluster."""
    _run_kubectl(["apply", "-f", str(manifest_path)])


def wait_until_broken(
    namespace: str,
    target_deployment: str,
    signals: list[str],
    timeout_s: int = 60,
    poll_s: int = 3,
) -> bool:
    """Poll pods and events until one of expected_failure_signals appears."""
    deadline = time.monotonic() + timeout_s
    while time.monotonic() < deadline:
        pods = _run_kubectl(["get", "pods", "-n", namespace, "-l", f"app={target_deployment}"], check=False).stdout
        events = _run_kubectl(["get", "events", "-n", namespace], check=False).stdout
        combined = f"{pods}\n{events}"
        if any(sig in combined for sig in signals):
            return True
        time.sleep(poll_s)
    return False


def capture_evidence(namespace: str, target_deployment: str) -> dict[str, Any]:
    """Capture pod describe, namespace events, and container logs."""
    pods_raw = _run_kubectl(
        ["get", "pods", "-n", namespace, "-l", f"app={target_deployment}", "-o", "jsonpath={.items[0].metadata.name}"],
        check=False,
    ).stdout.strip()
    pod_name = pods_raw or target_deployment

    describe = _run_kubectl(["describe", "pod", pod_name, "-n", namespace], check=False).stdout
    events = _run_kubectl(["get", "events", "-n", namespace, "--sort-by=.lastTimestamp"], check=False).stdout
    logs = _run_kubectl(["logs", pod_name, "-n", namespace, "--tail=50"], check=False).stdout
    prev_logs = _run_kubectl(["logs", pod_name, "-n", namespace, "--previous", "--tail=50"], check=False).stdout

    n_events = len([ln for ln in events.splitlines() if ln.strip()]) - 1
    n_warning = sum(1 for ln in events.splitlines() if "Warning" in ln)

    return {
        "pod_name": pod_name,
        "describe": describe,
        "events": events,
        "logs": prev_logs or logs,
        "n_events": max(0, n_events),
        "n_warning": n_warning,
    }


def verify_healed(
    namespace: str,
    target_deployment: str,
    timeout_s: int = 90,
    stable_s: int = 15,
    poll_s: int = 3,
) -> tuple[bool, str]:
    """Verify Deployment rollout is complete, all pods Ready, and restarts stay constant for stable_s."""
    deadline = time.monotonic() + timeout_s
    baseline_restarts: str | None = None
    stable_since = 0.0
    last_reason = "not checked"

    while time.monotonic() < deadline:
        res = _run_kubectl(
            [
                "get",
                "pods",
                "-n",
                namespace,
                "-l",
                f"app={target_deployment}",
                "-o",
                "jsonpath={range .items[*]}{.metadata.name}:{.status.phase}:{range .status.conditions[?(@.type=='Ready')]}{.status}{end}:{range .status.containerStatuses[*]}{.restartCount}{end}{\"\\n\"}{end}",
            ],
            check=False,
        )
        lines = [ln.strip() for ln in res.stdout.splitlines() if ln.strip()]
        if not lines:
            baseline_restarts = None
            last_reason = "no pods found"
        else:
            all_ready = True
            restarts_sig = []
            for ln in lines:
                parts = ln.split(":")
                phase = parts[1] if len(parts) > 1 else ""
                ready = parts[2] if len(parts) > 2 else ""
                restarts = parts[3] if len(parts) > 3 else "0"
                if phase != "Running" or ready != "True":
                    all_ready = False
                    last_reason = f"pod not ready (phase={phase}, ready={ready})"
                    break
                restarts_sig.append(restarts)

            if all_ready:
                sig = ",".join(restarts_sig)
                if baseline_restarts is None or sig != baseline_restarts:
                    baseline_restarts = sig
                    stable_since = time.monotonic()
                    last_reason = "waiting for stability"
                elif time.monotonic() - stable_since >= stable_s:
                    return True, f"pod Running & Ready, no restarts for {stable_s}s"
            else:
                baseline_restarts = None

        time.sleep(poll_s)

    return False, last_reason


def cleanup(namespace: str) -> None:
    """Delete all resources in namespace created by sre-eval or ai-sre-agent."""
    for label in CLEANUP_LABELS:
        _run_kubectl(
            ["delete", CLEANUP_KINDS, "-n", namespace, "-l", label, "--ignore-not-found"],
            check=False,
        )
