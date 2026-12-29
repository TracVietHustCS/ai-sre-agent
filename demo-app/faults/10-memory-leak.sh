#!/usr/bin/env bash
set -euo pipefail
NS="${NAMESPACE:-demo}"
MB="${1:-20}"
echo "[fault 10] Deploying shop-api v2 that leaks ${MB} MB per minute (limit 256Mi)..."
kubectl -n "$NS" set env deployment/shop-api APP_VERSION=v2 LEAK_MB_PER_MIN="$MB"
echo "Done. Memory của shop-api tăng đều; sau khoảng $((256 / MB)) phút sẽ OOMKilled nếu không ai làm gì."
echo "Sửa đúng: rollout_undo TRƯỚC khi crash (detector phải bắt được lúc memory đang tăng)."
