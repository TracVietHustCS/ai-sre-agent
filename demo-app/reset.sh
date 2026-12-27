#!/usr/bin/env bash
set -euo pipefail

DIR="$(cd "$(dirname "$0")" && pwd)"
NS="${NAMESPACE:-demo}"

echo "Đang reset shop-config và shop-api về trạng thái chuẩn (giữ nguyên shop-web & redis)..."
kubectl apply -n "$NS" -f "$DIR/manifests/01-shop-config.yaml"
kubectl apply -n "$NS" -f "$DIR/manifests/03-shop-api.yaml"
kubectl -n "$NS" rollout status deployment/shop-api --timeout=90s
echo "Reset xong! http://localhost:8080 không bị ngắt kết nối."
