#!/usr/bin/env bash
# Dựng Prometheus + Grafana trong k3s (namespace monitoring). Chạy lại bất cứ lúc nào, không mất gì.
set -euo pipefail
DIR="$(cd "$(dirname "$0")" && pwd)"
kubectl apply -f "$DIR/"
kubectl -n monitoring rollout status deployment/prometheus --timeout=180s
kubectl -n monitoring rollout status deployment/grafana --timeout=180s
echo
echo "Prometheus: http://127.0.0.1:30090   (Status > Targets: job shop và cadvisor phải UP)"
echo "Grafana:    http://127.0.0.1:30300   (dashboard Coffee Shop, không cần đăng nhập)"
echo "VM ở xa:    ssh -L 30090:127.0.0.1:30090 -L 30300:127.0.0.1:30300 <user>@<vm>"
