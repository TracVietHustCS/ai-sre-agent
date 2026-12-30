#!/usr/bin/env bash
set -euo pipefail
NS="${NAMESPACE:-demo}"
echo "[fault 03] Changing shop-api readinessProbe path to /healthzz..."
kubectl -n "$NS" patch deployment shop-api --type=strategic -p '{"spec":{"template":{"spec":{"containers":[{"name":"shop-api","readinessProbe":{"httpGet":{"path":"/healthzz","port":8000}}}]}}}}'
echo "Done. Pod shop-api vẫn Running nhưng 0/1 Ready, Service không có endpoint."
