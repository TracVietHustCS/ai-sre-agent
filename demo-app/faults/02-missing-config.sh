#!/usr/bin/env bash
set -euo pipefail
NS="${NAMESPACE:-demo}"
echo "[fault 02] Deleting ConfigMap shop-config..."
kubectl -n "$NS" delete configmap shop-config --ignore-not-found
kubectl -n "$NS" rollout restart deployment/shop-api
echo "Done. Pod shop-api mới sẽ kẹt CreateContainerConfigError."
