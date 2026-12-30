#!/usr/bin/env bash
set -euo pipefail
NS="${NAMESPACE:-demo}"
echo "[fault 04] Lowering shop-api memory limit to 48Mi..."
kubectl -n "$NS" patch deployment shop-api --type=strategic -p '{"spec":{"template":{"spec":{"containers":[{"name":"shop-api","resources":{"requests":{"memory":"32Mi"},"limits":{"memory":"48Mi"}}}]}}}}'
echo "Done. Bấm nút 'Tạo báo cáo (~80Mi RAM)' trên web sẽ làm shop-api bị OOMKilled."
