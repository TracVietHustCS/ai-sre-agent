#!/usr/bin/env bash
set -euo pipefail

DIR="$(cd "$(dirname "$0")" && pwd)"
FAULT="${1:-}"

case "$FAULT" in
  bad-release|01)     bash "$DIR/faults/01-bad-release.sh" ;;
  missing-config|02)  bash "$DIR/faults/02-missing-config.sh" ;;
  bad-probe|03)       bash "$DIR/faults/03-bad-probe.sh" ;;
  oom-report|04)      bash "$DIR/faults/04-oom-report.sh" ;;
  wrong-redis|05)     bash "$DIR/faults/05-wrong-redis.sh" ;;
  payment-down|06)    bash "$DIR/faults/06-payment-down.sh" ;;
  *)
    echo "Cách dùng: bash demo-app/break.sh <kịch-bản>"
    echo "Các kịch bản hỗ trợ:"
    echo "  bad-release     (01) - Deploy shop-api v2 bị crash (CrashLoopBackOff)"
    echo "  missing-config  (02) - Xóa ConfigMap shop-config (CreateContainerConfigError)"
    echo "  bad-probe       (03) - Đổi readinessProbe sai /healthzz (0/1 Ready)"
    echo "  oom-report      (04) - Hạ RAM limit 48Mi (bấm Tạo báo cáo -> OOMKilled)"
    echo "  wrong-redis     (05) - Đổi REDIS_HOST=redis-cache (lỗi kết nối Redis)"
    echo "  payment-down    (06) - Gọi payment.example:443 (lỗi ngoài cluster -> escalate)"
    exit 1
    ;;
esac
