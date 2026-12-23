"""Generate normalized labeled dataset (data/samples.jsonl) from scenarios/."""

from __future__ import annotations

import argparse
import json
from pathlib import Path

import yaml

from injector.normalize import normalize_text
from injector.runner import apply_manifest, capture_evidence, cleanup, wait_until_broken


def generate_dataset(scenarios_dir: Path, output_path: Path, namespace: str = "demo") -> int:
    """Inject each scenario, capture evidence, normalize, and write JSONL."""
    output_path.parent.mkdir(parents=True, exist_ok=True)
    count = 0

    with output_path.open("w", encoding="utf-8") as fh:
        for sc_dir in sorted(p for p in scenarios_dir.iterdir() if p.is_dir()):
            expected_file = sc_dir / "expected.yaml"
            break_file = sc_dir / "break.yaml"
            if not expected_file.exists() or not break_file.exists():
                continue

            expected = yaml.safe_load(expected_file.read_text(encoding="utf-8"))
            cleanup(namespace)
            apply_manifest(break_file)
            wait_until_broken(
                namespace,
                expected["target_deployment"],
                expected.get("expected_failure_signals", []),
            )
            ev = capture_evidence(namespace, expected["target_deployment"])
            raw_text = f"=== DESCRIBE ===\n{ev['describe']}\n=== EVENTS ===\n{ev['events']}\n=== LOGS ===\n{ev['logs']}"
            record = {
                "scenario_id": expected["id"],
                "category": expected["category"],
                "agent_category": expected.get("agent_category", expected["category"]),
                "difficulty": expected.get("difficulty", "easy"),
                "text": normalize_text(raw_text),
            }
            fh.write(json.dumps(record, ensure_ascii=False) + "\n")
            count += 1
            cleanup(namespace)

    return count


def main() -> None:
    parser = argparse.ArgumentParser(description="Generate labeled dataset from scenarios/")
    parser.add_argument("--scenarios", type=Path, default=Path("scenarios"))
    parser.add_argument("--output", type=Path, default=Path("data/samples.jsonl"))
    parser.add_argument("--namespace", default="demo")
    args = parser.parse_args()
    n = generate_dataset(args.scenarios, args.output, args.namespace)
    print(f"Generated {n} samples -> {args.output}")


if __name__ == "__main__":
    main()
