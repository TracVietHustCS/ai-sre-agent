#!/usr/bin/env bash
# Khởi động môi trường dev + dashboard.
#   scripts/start.sh            mock:  UI dữ liệu giả, không cần hạ tầng                        ($0)
#   scripts/start.sh kube       kube:  bật hạ tầng, UI đọc pod THẬT, không có agent/LLM         ($0)
#   scripts/start.sh agent      agent: bật hạ tầng + agent-backend, UI dùng agent THẬT   (tốn tiền MỖI lần Heal)
# Không chế độ nào tự gọi model Bedrock khi khởi động (không dùng LiteLLM /health, không chạy smoke test).
set -euo pipefail
 
MODE="${1:-mock}"
case "$MODE" in mock|kube|agent) ;; *) echo "Dùng: $0 [mock|kube|agent]"; exit 2 ;; esac
 
ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
export KUBECONFIG="${KUBECONFIG:-$HOME/.kube/config}"
ok()   { echo "✓ $*"; }
fail() { echo "✗ $*" >&2; exit 1; }
 
# venv dùng lại được; cài lại khi requirements.txt đổi
ensure_venv() {  # $1 = thư mục có requirements.txt
  local dir="$1" stamp
  stamp="$(sha256sum "$dir/requirements.txt" | cut -c1-16)"
  if [ ! -f "$dir/.venv/.req-$stamp" ]; then
    echo "… cài thư viện cho $(basename "$dir")"
    python3 -m venv "$dir/.venv" || fail "thiếu python3-venv (sudo apt install python3-venv)"
    "$dir/.venv/bin/pip" install -q -r "$dir/requirements.txt"
    rm -f "$dir"/.venv/.req-* && touch "$dir/.venv/.req-$stamp"
  fi
}
 
wait_port() {  # $1 = port, $2 = tên
  for _ in $(seq 1 90); do
    (exec 3<>"/dev/tcp/127.0.0.1/$1") 2>/dev/null && return 0
    sleep 1
  done
  fail "$2 chưa mở port $1 (xem: cd infra && docker compose logs $2)"
}
 
# ----------------------------------------------------------------------------- hạ tầng (kube, agent)
if [ "$MODE" != "mock" ]; then
  [ -f "$ROOT/infra/.env" ] || fail "chưa có infra/.env (cp infra/.env.example infra/.env rồi điền)"
 
  node_ready() {
    local s
    s="$(kubectl get nodes -o jsonpath='{.items[*].status.conditions[?(@.type=="Ready")].status}' 2>/dev/null || true)"
    [[ " $s " == *" True "* ]]
  }
  if ! node_ready; then
    echo "… k3s chưa Ready, chạy bootstrap (cài/khởi động k3s; không gọi LLM)"
    bash "$ROOT/infra/bootstrap.sh"
    node_ready || fail "k3s vẫn chưa Ready (sudo journalctl -u k3s hoặc /var/log/k3s.log)"
  fi
  kubectl get namespace demo >/dev/null 2>&1 || kubectl create namespace demo >/dev/null
  ok "k3s Ready (namespace demo)"
 
  (cd "$ROOT/infra" && docker compose up -d postgres qdrant litellm)
  wait_port 5432 postgres; wait_port 6333 qdrant; wait_port 4000 litellm
  curl -sf http://127.0.0.1:6333/readyz >/dev/null || fail "Qdrant chưa sẵn sàng"
  ok "Qdrant         http://127.0.0.1:6333/dashboard"
  for _ in $(seq 1 60); do                                    # readiness: đã nối DB, KHÔNG gọi model
    curl -sf http://127.0.0.1:4000/health/readiness >/dev/null && break
    sleep 2
  done
  curl -sf http://127.0.0.1:4000/health/readiness >/dev/null || fail "LiteLLM chưa sẵn sàng (docker compose logs litellm)"
  ok "LiteLLM        http://127.0.0.1:4000/ui"
fi
 
# ----------------------------------------------------------------------------- agent-backend (agent)
BACKEND_PID=""
cleanup() { [ -n "$BACKEND_PID" ] && kill "$BACKEND_PID" 2>/dev/null || true; }
trap cleanup EXIT INT TERM
 
if [ "$MODE" = "agent" ]; then
  ensure_venv "$ROOT/agent-backend"
  # nạp key vào môi trường của tiến trình này, KHÔNG in ra
  set -a; . "$ROOT/infra/.env"; set +a
  export DATABASE_URL="postgresql://${POSTGRES_USER:-sre}:${POSTGRES_PASSWORD:?thiếu POSTGRES_PASSWORD trong .env}@127.0.0.1:5432/agent"
  export LITELLM_URL="${LITELLM_URL:-http://127.0.0.1:4000/v1}" DEFAULT_TIER="${DEFAULT_TIER:-strong}"
  : "${LITELLM_MASTER_KEY:?thiếu LITELLM_MASTER_KEY trong .env}"
  LOG="$ROOT/agent-backend/backend.log"
  (cd "$ROOT/agent-backend" && exec .venv/bin/uvicorn app.main:app --host 127.0.0.1 --port 8000) >"$LOG" 2>&1 &
  BACKEND_PID=$!
  for _ in $(seq 1 30); do
    curl -sf http://127.0.0.1:8000/healthz >/dev/null && break
    kill -0 "$BACKEND_PID" 2>/dev/null || fail "agent-backend dừng khi khởi động, xem $LOG"
    sleep 1
  done
  curl -sf http://127.0.0.1:8000/healthz >/dev/null || fail "agent-backend không phản hồi, xem $LOG"
  ok "agent-backend  http://127.0.0.1:8000   (log: tail -f $LOG)"
  echo "  ! Mỗi lần bấm Heal sẽ gọi Bedrock (khoảng 1 cent/ca)"
fi
 
# ----------------------------------------------------------------------------- dashboard
UI_DIR="$ROOT/agent-interface"
ensure_venv "$UI_DIR"
case "$MODE" in
  mock)  UI_ENV=(DASHBOARD_MOCK=1) ;;
  kube)  UI_ENV=(DASHBOARD_MOCK=0 AGENT_BACKEND_URL=http://127.0.0.1:8000) ;;  # pod thật; chat sẽ báo lỗi vì không có backend
  agent) UI_ENV=(DASHBOARD_MOCK=0 AGENT_BACKEND_URL=http://127.0.0.1:8000) ;;
esac
ok "Dashboard ($MODE) http://127.0.0.1:8501   (VM ở xa: ssh -L 8501:127.0.0.1:8501 <user>@<vm>)"
[ "$MODE" = "kube" ] && echo "  ! Chế độ kube: bảng pod là thật, khung chat không dùng được (chưa bật agent)"
echo "  Ctrl+C để dừng${BACKEND_PID:+ (tắt luôn agent-backend)}"
cd "$UI_DIR"
env "${UI_ENV[@]}" .venv/bin/streamlit run app.py --server.address 127.0.0.1 --server.port 8501