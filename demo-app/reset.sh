#!/usr/bin/env bash
set -euo pipefail

DIR="$(cd "$(dirname "$0")" && pwd)"
NS="${NAMESPACE:-demo}"

echo "Đang reset shop-config và shop-api về trạng thái chuẩn (giữ nguyên shop-web & redis)..."
# gỡ ca 08 và 09 nếu đang chạy (không lỗi nếu không có gì để gỡ)
kubectl -n "$NS" exec deploy/redis -- redis-cli CLIENT UNPAUSE >/dev/null 2>&1 || true
if [ -f /tmp/shop-spike.pid ]; then kill "$(cat /tmp/shop-spike.pid)" 2>/dev/null || true; rm -f /tmp/shop-spike.pid; fi
kubectl apply -n "$NS" -f "$DIR/manifests/01-shop-config.yaml"
kubectl apply -n "$NS" -f "$DIR/manifests/03-shop-api.yaml"
kubectl -n "$NS" rollout status deployment/shop-api --timeout=90s
echo "Reset xong! http://localhost:8080 không bị ngắt kết nối."
