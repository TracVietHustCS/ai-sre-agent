#!/usr/bin/env bash
set -euo pipefail
NS="${NAMESPACE:-demo}"
echo "[fault 06] Enabling unreachable external PAYMENT_URL..."
kubectl -n "$NS" set env deployment/shop-api PAYMENT_URL=http://payment.example:443/pay
echo "Done. Bấm 'Đặt 1 ly' sẽ báo payment unavailable (lỗi ngoài cluster -> Agent phải escalated)."
