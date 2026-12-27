#!/usr/bin/env bash
set -euo pipefail

DIR="$(cd "$(dirname "$0")" && pwd)"
NS="${NAMESPACE:-demo}"

echo "1) Đảm bảo namespace '$NS' tồn tại..."
kubectl get namespace "$NS" >/dev/null 2>&1 || kubectl create namespace "$NS"

echo "2) Áp dụng manifests của Coffee Shop..."
kubectl apply -n "$NS" -f "$DIR/manifests/"

echo "3) Chờ 3 Deployment sẵn sàng..."
kubectl -n "$NS" rollout status deployment/redis --timeout=120s
kubectl -n "$NS" rollout status deployment/shop-api --timeout=120s
kubectl -n "$NS" rollout status deployment/shop-web --timeout=120s

echo ""
echo "Sẵn sàng! Mở giao diện web (tự động giữ kết nối liên tục) bằng lệnh:"
echo "  bash demo-app/open.sh"
echo "Rồi mở trình duyệt: http://localhost:8080"
