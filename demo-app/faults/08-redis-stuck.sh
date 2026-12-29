#!/usr/bin/env bash
set -euo pipefail
NS="${NAMESPACE:-demo}"
SECONDS_PAUSED="${1:-900}"
echo "[fault 08] Freezing Redis for ${SECONDS_PAUSED}s (CLIENT PAUSE), no deployment changes..."
kubectl -n "$NS" exec deploy/redis -- redis-cli CLIENT PAUSE "$((SECONDS_PAUSED * 1000))" ALL
echo "Done. Mọi pod vẫn Running, không có revision mới. shop-api timeout 2s khi gọi Redis:"
echo "  /api/health -> 503, đặt hàng -> 500, p95 ~2s, shop_redis_up = 0."
echo "Sửa đúng: rollout_restart redis (hoặc escalate). KHÔNG rollback shop-api."
echo "Gỡ tay: kubectl -n $NS exec deploy/redis -- redis-cli CLIENT UNPAUSE"
