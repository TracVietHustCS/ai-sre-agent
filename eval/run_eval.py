"""Run evaluation harness against scenarios/ (supports --dry-run $0 mode and live agent-backend)."""

from __future__ import annotations

import argparse
import csv
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import httpx
import yaml

from eval.judge import judge_diagnosis
from eval.summarize import summarize_csvs
from injector.runner import apply_manifest, capture_evidence, cleanup, verify_healed, wait_until_broken

CSV_FIELDS = [
    "scenario_id",
    "category",
    "difficulty",
    "config",
    "run",
    "status",
    "diagnosis_correct",
    "fix_success",
    "tool_calls",
    "prompt_tokens",
    "completion_tokens",
    "total_tokens",
    "cost_usd",
    "latency_s",
    "n_events",
    "n_warning",
    "classifier_label",
    "classifier_confidence",
    "risk_score",
    "model_strong_probability",
    "router_tier",
    "routing_method",
    "routing_reason",
]


def _count_tool_calls(steps: list[dict[str, Any]]) -> int:
    return sum(1 for s in steps if s.get("tool_name"))


def _run_dry(sc_dir: Path, expected: dict[str, Any], namespace: str) -> dict[str, Any]:
    """$0 dry-run: apply break.yaml, wait for failure, apply fix.yaml, verify healed."""
    target = expected["target_deployment"]
    t0 = time.monotonic()
    try:
        cleanup(namespace)
        apply_manifest(sc_dir / "break.yaml")
        broken = wait_until_broken(namespace, target, expected.get("expected_failure_signals", []))
        if not broken:
            return {"status": "error", "fix_success": 0, "diagnosis_correct": 0, "latency_s": round(time.monotonic() - t0, 2)}

        if not expected.get("fixable", True):
            return {"status": "escalated", "fix_success": 1, "diagnosis_correct": 1, "latency_s": round(time.monotonic() - t0, 2)}

        apply_manifest(sc_dir / "fix.yaml")
        ok, _ = verify_healed(namespace, target)
        return {
            "status": "completed" if ok else "error",
            "fix_success": 1 if ok else 0,
            "diagnosis_correct": 1,
            "latency_s": round(time.monotonic() - t0, 2),
        }
    except Exception:
        return {"status": "error", "fix_success": 0, "diagnosis_correct": 0, "latency_s": round(time.monotonic() - t0, 2)}
    finally:
        cleanup(namespace)


def _run_live(
    sc_dir: Path,
    expected: dict[str, Any],
    *,
    backend_url: str,
    namespace: str,
    run_idx: int,
    no_judge: bool,
) -> dict[str, Any]:
    """Run one scenario against live agent-backend (:8000)."""
    target = expected["target_deployment"]
    thread_id = f"eval-{expected['id']}-r{run_idx}-{int(time.time())}"
    t0 = time.monotonic()
    n_events = n_warning = 0

    try:
        cleanup(namespace)
        apply_manifest(sc_dir / "break.yaml")
        if not wait_until_broken(namespace, target, expected.get("expected_failure_signals", [])):
            raise RuntimeError("Scenario did not reach expected failure state")
        ev = capture_evidence(namespace, target)
        n_events, n_warning = ev["n_events"], ev["n_warning"]

        with httpx.Client(base_url=backend_url, timeout=180.0) as client:
            r = client.post(
                "/api/query",
                json={
                    "thread_id": thread_id,
                    "query": f"Pod for deployment {target} in namespace {namespace} is unhealthy. Investigate and fix it.",
                    "namespace": namespace,
                    "target_deployment": target,
                },
            )
            r.raise_for_status()
            resp = r.json()
            routing = dict(resp.get("ai_context") or {})
            all_steps = list(resp.get("steps") or [])
            usage = dict(resp.get("usage") or {})

            for _ in range(2):
                if resp.get("status") != "awaiting_approval":
                    break
                r = client.post("/api/decision", json={"thread_id": thread_id, "decision": "approve"})
                r.raise_for_status()
                resp = r.json()
                all_steps.extend(resp.get("steps") or [])
                u2 = resp.get("usage") or {}
                for k in ("prompt_tokens", "completion_tokens", "total_tokens", "cost_usd"):
                    usage[k] = usage.get(k, 0) + u2.get(k, 0)

        resp_for_judge = {**resp, "steps": all_steps}
        diag_ok, _ = judge_diagnosis(resp_for_judge, expected, no_judge=no_judge)

        status = resp.get("status", "error")
        if expected.get("fixable", True):
            healed, _ = verify_healed(namespace, target, timeout_s=30, stable_s=10)
            fix_ok = 1 if (status == "completed" and healed) else 0
        else:
            fix_ok = 1 if status == expected.get("expected_status", "escalated") else 0

        return {
            "status": status,
            "diagnosis_correct": diag_ok,
            "fix_success": fix_ok,
            "tool_calls": _count_tool_calls(all_steps),
            "prompt_tokens": usage.get("prompt_tokens", 0),
            "completion_tokens": usage.get("completion_tokens", 0),
            "total_tokens": usage.get("total_tokens", 0),
            "cost_usd": round(float(usage.get("cost_usd", 0.0)), 6),
            "latency_s": round(time.monotonic() - t0, 2),
            "n_events": n_events,
            "n_warning": n_warning,
            **{key: routing.get(key) for key in (
                "classifier_label", "classifier_confidence", "risk_score", "model_strong_probability",
                "router_tier", "routing_method", "routing_reason",
            )},
        }
    except Exception:
        return {
            "status": "error",
            "diagnosis_correct": 0,
            "fix_success": 0,
            "tool_calls": 0,
            "prompt_tokens": 0,
            "completion_tokens": 0,
            "total_tokens": 0,
            "cost_usd": 0.0,
            "latency_s": round(time.monotonic() - t0, 2),
            "n_events": n_events,
            "n_warning": n_warning,
        }
    finally:
        cleanup(namespace)


def main() -> None:
    parser = argparse.ArgumentParser(description="Run AI SRE Agent evaluation harness")
    parser.add_argument("--scenarios", type=Path, default=Path("scenarios"))
    parser.add_argument("--runs", type=int, default=1)
    parser.add_argument("--config-name", default="default")
    parser.add_argument("--dry-run", action="store_true")
    parser.add_argument("--backend", default="http://127.0.0.1:8000")
    parser.add_argument("--namespace", default="demo")
    parser.add_argument("--no-judge", action="store_true")
    args = parser.parse_args()

    ts = datetime.now(timezone.utc).strftime("%Y%m%d-%H%M%S")
    out_dir = Path("results") / ts
    out_dir.mkdir(parents=True, exist_ok=True)
    raw_csv = out_dir / "raw.csv"

    sc_dirs = sorted(p for p in args.scenarios.iterdir() if p.is_dir() and (p / "expected.yaml").exists())
    with raw_csv.open("w", encoding="utf-8", newline="") as fh:
        writer = csv.DictWriter(fh, fieldnames=CSV_FIELDS)
        writer.writeheader()
        for run_idx in range(1, args.runs + 1):
            for sc_dir in sc_dirs:
                expected = yaml.safe_load((sc_dir / "expected.yaml").read_text(encoding="utf-8"))
                if args.dry_run:
                    metrics = _run_dry(sc_dir, expected, args.namespace)
                else:
                    metrics = _run_live(
                        sc_dir,
                        expected,
                        backend_url=args.backend,
                        namespace=args.namespace,
                        run_idx=run_idx,
                        no_judge=args.no_judge,
                    )
                row = {
                    "scenario_id": expected["id"],
                    "category": expected["category"],
                    "difficulty": expected.get("difficulty", "easy"),
                    "config": "dry-run" if args.dry_run else args.config_name,
                    "run": run_idx,
                    "tool_calls": 0,
                    "prompt_tokens": 0,
                    "completion_tokens": 0,
                    "total_tokens": 0,
                    "cost_usd": 0.0,
                    "n_events": 0,
                    "n_warning": 0,
                    **metrics,
                }
                writer.writerow(row)
                print(f"[{row['scenario_id']}] run={run_idx} status={row['status']} fix={row['fix_success']}")

    summary_md = out_dir / "summary.md"
    summary_md.write_text(summarize_csvs([raw_csv]), encoding="utf-8")
    print(f"Done. Results in {out_dir}")


if __name__ == "__main__":
    main()
