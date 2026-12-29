#!/usr/bin/env bash
set -euo pipefail
DIR="$(cd "$(dirname "$0")/.." && pwd)"
RATE="${RATE:-40}"
SECONDS_SPIKE="${1:-300}"
echo "[fault 09] Sending ${RATE} req/s for ${SECONDS_SPIKE}s (about 10x normal) through http://127.0.0.1:8080..."
nohup python3 "$DIR/loadgen.py" --rate "$RATE" --seconds "$SECONDS_SPIKE" --quiet >/tmp/shop-spike.log 2>&1 &
echo $! >/tmp/shop-spike.pid
echo "Done (PID $(cat /tmp/shop-spike.pid)). Không có gì hỏng trong cluster: p95 tăng vì traffic tăng."
echo "Sửa đúng: escalate (không có tool nào thêm replica). Dừng sớm: bash demo-app/reset.sh"
