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
  slow-release|07)    bash "$DIR/faults/07-slow-release.sh" ;;
  redis-stuck|08)     bash "$DIR/faults/08-redis-stuck.sh" "${2:-900}" ;;
  traffic-spike|09)   bash "$DIR/faults/09-traffic-spike.sh" "${2:-300}" ;;
  memory-leak|10)     bash "$DIR/faults/10-memory-leak.sh" "${2:-20}" ;;
  *)
    echo "Cách dùng: bash demo-app/break.sh <kịch-bản>"
    echo "Các kịch bản hỗ trợ:"
    echo "  bad-release     (01) - Deploy shop-api v2 bị crash (CrashLoopBackOff)"
    echo "  missing-config  (02) - Xóa ConfigMap shop-config (CreateContainerConfigError)"
    echo "  bad-probe       (03) - Đổi readinessProbe sai /healthzz (0/1 Ready)"
    echo "  oom-report      (04) - Hạ RAM limit 48Mi (bấm Tạo báo cáo -> OOMKilled)"
    echo "  wrong-redis     (05) - Đổi REDIS_HOST=redis-cache (lỗi kết nối Redis)"
    echo "  payment-down    (06) - Gọi payment.example:443 (lỗi ngoài cluster -> escalate)"
    echo "  --- 4 ca chỉ thấy qua metric (pod vẫn Running), dành cho anomaly detector ---"
    echo "  slow-release    (07) - v2 trả lời chậm 2s, probe vẫn OK           -> rollback"
    echo "  redis-stuck     (08) - Đóng băng Redis, không có deploy mới        -> restart redis"
    echo "  traffic-spike   (09) - Tải tăng 10 lần trong 5 phút                -> escalate"
    echo "  memory-leak     (10) - v2 rò 20 MB/phút, crash sau ~12 phút         -> rollback sớm"
    exit 1
    ;;
esac
