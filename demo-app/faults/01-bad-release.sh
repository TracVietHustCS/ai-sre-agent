#!/usr/bin/env bash
set -euo pipefail
NS="${NAMESPACE:-demo}"
echo "[fault 01] Deploying broken shop-api v2 (FAIL_ON_BOOT=1)..."
kubectl -n "$NS" set env deployment/shop-api APP_VERSION=v2 FAIL_ON_BOOT=1
echo "Done. shop-api sẽ crash (CrashLoopBackOff) và web tự chuyển banner đỏ."
