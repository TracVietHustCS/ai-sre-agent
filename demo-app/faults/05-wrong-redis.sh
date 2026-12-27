#!/usr/bin/env bash
set -euo pipefail
NS="${NAMESPACE:-demo}"
echo "[fault 05] Setting REDIS_HOST to wrong address (redis-cache)..."
kubectl -n "$NS" set env deployment/shop-api REDIS_HOST=redis-cache
echo "Done. shop-api sẽ báo lỗi kết nối Redis trên web và trong log."
