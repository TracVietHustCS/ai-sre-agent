#!/usr/bin/env bash
set -euo pipefail
NS="${NAMESPACE:-demo}"
echo "[fault 07] Deploying shop-api v2 that answers every request 2 seconds late..."
kubectl -n "$NS" set env deployment/shop-api APP_VERSION=v2 SLOW_MS=2000
echo "Done. Pod vẫn Running và Ready (probe /healthz không bị chậm). Chỉ metric p95 tăng vọt."
echo "Sửa đúng: rollout_undo (có deploy mới ngay trước khi chậm)."
