"""Gọi thử 7 tool đọc trên cluster thật, KHÔNG cần LLM.

In ra đúng đoạn text mà LLM sẽ nhận được, để kiểm tra bằng mắt: có đủ bằng chứng
cho từng ca chưa, có gì thừa hay khó hiểu không.

Chạy từ thư mục agent-backend/:
    python scripts/try_tools.py                 # toàn cảnh namespace demo + chi tiết mọi pod
    python scripts/try_tools.py --pod bravo     # chỉ các pod có tên bắt đầu bằng "bravo"
    python scripts/try_tools.py --schema        # in JSON schema của 7 tool (cái LLM nhìn thấy)

Tool được gọi bằng .invoke({...}), đúng con đường mà LangChain dùng khi LLM yêu cầu gọi tool.
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))   # để import được gói app/

from app.tools.kube import kube                                 # noqa: E402
from app.tools.read import (READ_TOOLS, describe_pod, get_deployment, get_pod_events,  # noqa: E402
                            get_pod_logs, list_namespace_resources, list_nodes, list_pods)


def show(tool, args: dict) -> None:
    call = f"{tool.name}({', '.join(f'{k}={v!r}' for k, v in args.items())})"
    print(f"\n\033[1;36m▶ {call}\033[0m")
    print(tool.invoke(args))


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--namespace", "-n", default="demo")
    ap.add_argument("--pod", help="chỉ xem pod có tên bắt đầu bằng chuỗi này")
    ap.add_argument("--schema", action="store_true", help="in JSON schema của các tool rồi thoát")
    a = ap.parse_args()

    if a.schema:
        from langchain_core.utils.function_calling import convert_to_openai_tool
        for t in READ_TOOLS:
            print(json.dumps(convert_to_openai_tool(t), indent=2, ensure_ascii=False))
        return

    ns = a.namespace
    if not a.pod:
        show(list_pods, {"namespace": ns})
        show(list_nodes, {})
        show(list_namespace_resources, {"namespace": ns})

    pods = kube.core.list_namespaced_pod(ns).items
    print(f"\n(kết nối qua: {kube.source})")
    for p in pods:
        name = p.metadata.name
        if a.pod and not name.startswith(a.pod):
            continue
        print(f"\n\033[1;33m===== {name} =====\033[0m")
        show(describe_pod, {"namespace": ns, "pod_name": name})
        show(get_pod_events, {"namespace": ns, "pod_name": name})
        restarted = any((s.restart_count or 0) > 0 for s in (p.status.container_statuses or []))
        if p.status.phase == "Running" or restarted:
            show(get_pod_logs, {"namespace": ns, "pod_name": name, "previous": restarted})
        owners = p.metadata.owner_references or []
        if owners and owners[0].kind == "ReplicaSet":
            show(get_deployment, {"namespace": ns, "name": owners[0].name.rsplit("-", 1)[0]})

    # Thử một lỗi cố ý: LLM đoán sai tên pod thì nhận được gì?
    print("\n\033[1;33m===== lỗi cố ý: tên pod không tồn tại =====\033[0m")
    show(describe_pod, {"namespace": ns, "pod_name": "does-not-exist"})


if __name__ == "__main__":
    main()
