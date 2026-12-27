#!/usr/bin/env bash
set -euo pipefail

DIR="$(cd "$(dirname "$0")" && pwd)"
NS="${NAMESPACE:-demo}"

echo "Đang dọn sạch Coffee Shop trong namespace '$NS'..."
kubectl delete -n "$NS" -f "$DIR/manifests/" --ignore-not-found
echo "Đã dọn xong."
