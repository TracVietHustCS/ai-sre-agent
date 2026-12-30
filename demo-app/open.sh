#!/usr/bin/env bash
set -uo pipefail

NS="${NAMESPACE:-demo}"
PORT="${LOCAL_PORT:-8080}"

trap 'echo ""; echo "Đã tắt port-forward."; exit 0' INT TERM

echo "Đang giữ kết nối tới Coffee Shop tại: http://localhost:${PORT}"
echo "(Tự động nối lại nếu rớt mạng hoặc sau khi cleanup/deploy. Bấm Ctrl+C để dừng.)"

while true; do
  if kubectl -n "$NS" get svc/shop-web >/dev/null 2>&1; then
    kubectl port-forward -n "$NS" svc/shop-web "${PORT}:80" >/dev/null 2>&1 || true
  fi
  sleep 1
done
