#!/usr/bin/env bash
# Startup & test helper for AI SRE Agent.
#
# Starts the currently implemented components and lets you test each feature:
#   - Infrastructure: k3s (Kubernetes), Postgres (:5432), Qdrant (:6333), LiteLLM (:4000)
#   - Infra smoke test: infra/smoke-test.sh
#   - Backend unit tests: pytest (80 tests covering kube, read, write, guards, llm, try_react)
#   - Demo fault workloads: agent-backend/scripts/demo-faults.yaml in namespace "demo"
#   - Read-only K8s tools check (no LLM): agent-backend/scripts/try_tools.py
#   - Live ReAct diagnosis (via LiteLLM): agent-backend/scripts/try_react.py
#   - Optional Bedrock capability smoke test: scripts/smoke_bedrock.py
#   - Streamlit dashboard (MOCK mode): agent-interface/app.py on http://127.0.0.1:8501
#
# Note: agent-backend/app/main.py (FastAPI server) and app/agent/* (LangGraph)
# are currently empty placeholder files, so the dashboard runs with DASHBOARD_MOCK=1.
#
# Usage:
#   bash scripts/start-all.sh [command] [options]
#
# Commands:
#   all             Run full stack: infra -> smoke -> tests -> faults -> tools -> react -> ui (default)
#   infra           Ensure k3s, Postgres, Qdrant, LiteLLM are up and ready
#   smoke           Run infra/smoke-test.sh
#   tests           Run agent-backend pytest suite
#   faults          Apply demo-faults.yaml to namespace demo and show pod status
#   tools           Run try_tools.py against namespace demo (no LLM cost)
#   react [DEP] [TIER]  Run try_react.py (defaults: DEP=bravo, TIER=cheap)
#   bedrock         Run scripts/smoke_bedrock.py across LiteLLM models
#   ui              Start Streamlit dashboard (DASHBOARD_MOCK=1) on :8501
#   clean-faults    Delete demo-faults.yaml resources from namespace demo
#   down            Stop Docker Compose services (postgres, qdrant, litellm); keeps data
#   help            Show this help message
#
# Options (for 'all'):
#   --skip-llm      Skip the live LiteLLM ReAct step (zero LLM API cost)
#   --with-bedrock  Also run scripts/smoke_bedrock.py (< $0.05)
#   --no-ui         Do not launch the Streamlit dashboard at the end
#   --deployment D  Deployment name for try_react.py (default: bravo)
#   --tier T        LLM tier for try_react.py: cheap | strong (default: cheap)
set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
INFRA_DIR="$ROOT/infra"
BACKEND_DIR="$ROOT/agent-backend"
UI_DIR="$ROOT/agent-interface"
BACKEND_VENV="$BACKEND_DIR/.venv"
UI_VENV="$UI_DIR/.venv"

# /usr/local/bin/kubectl is often symlinked to k3s, which defaults to
# /etc/rancher/k3s/k3s.yaml (root-only). Point KUBECONFIG at the user copy.
export KUBECONFIG="${KUBECONFIG:-$HOME/.kube/config}"

log()  { printf '\n\033[1;34m==> %s\033[0m\n' "$*"; }
ok()   { printf '\033[32m  ✓ %s\033[0m\n' "$*"; }
warn() { printf '\033[33m  ! %s\033[0m\n' "$*"; }
die()  { printf '\n\033[1;31m✗ %s\033[0m\n' "$*" >&2; exit 1; }

usage() {
  sed -n '2,39p' "$0" | sed 's/^# \{0,1\}//'
}

load_env() {
  [ -f "$INFRA_DIR/.env" ] || die "Missing infra/.env. Run: cp infra/.env.example infra/.env and fill in keys."
  set -a
  # shellcheck disable=SC1091
  . "$INFRA_DIR/.env"
  set +a
}

wait_port() {
  local name=$1 port=$2 timeout_tries=${3:-60}
  for _ in $(seq 1 "$timeout_tries"); do
    if (exec 3<>"/dev/tcp/127.0.0.1/$port") 2>/dev/null; then
      ok "$name listening on 127.0.0.1:$port"
      return 0
    fi
    sleep 2
  done
  (cd "$INFRA_DIR" && docker compose logs --tail 30 "$name") || true
  die "$name did not open port $port"
}

check_prereqs() {
  command -v docker >/dev/null || die "docker not found"
  docker compose version >/dev/null 2>&1 || die "docker compose plugin not found"
  command -v python3 >/dev/null || die "python3 not found"
  [ -f "$INFRA_DIR/.env" ] || die "Missing infra/.env. Run: cp infra/.env.example infra/.env and fill in keys."
}

ensure_backend_venv() {
  if [ ! -x "$BACKEND_VENV/bin/python" ]; then
    log "Creating agent-backend Python venv"
    python3 -m venv "$BACKEND_VENV"
    "$BACKEND_VENV/bin/pip" install -q -r "$BACKEND_DIR/requirements.txt"
  elif ! "$BACKEND_VENV/bin/python" -c "import kubernetes, langchain_openai, langgraph, pytest" >/dev/null 2>&1; then
    log "Installing agent-backend dependencies"
    "$BACKEND_VENV/bin/pip" install -q -r "$BACKEND_DIR/requirements.txt"
  fi
}

ensure_ui_venv() {
  if [ ! -x "$UI_VENV/bin/streamlit" ]; then
    log "Creating agent-interface Python venv and installing Streamlit"
    python3 -m venv "$UI_VENV"
    "$UI_VENV/bin/pip" install -q -r "$UI_DIR/requirements.txt"
  fi
}

cmd_infra() {
  check_prereqs
  log "Ensuring Kubernetes (k3s) is ready"
  if [ -r "$KUBECONFIG" ] && kubectl get nodes 2>/dev/null | grep -q " Ready "; then
    ok "k3s already Ready (using $KUBECONFIG)"
    kubectl get namespace demo >/dev/null 2>&1 || kubectl create namespace demo
  else
    warn "k3s not ready via $KUBECONFIG; running infra/bootstrap.sh"
    bash "$INFRA_DIR/bootstrap.sh"
  fi

  log "Starting Docker Compose services (postgres, qdrant, litellm)"
  (cd "$INFRA_DIR" && docker compose up -d postgres qdrant litellm)

  log "Waiting for service ports"
  wait_port postgres 5432
  wait_port qdrant   6333
  wait_port litellm  4000
}

cmd_smoke() {
  load_env
  log "Running infra/smoke-test.sh"
  bash "$INFRA_DIR/smoke-test.sh"
}

cmd_tests() {
  ensure_backend_venv
  log "Running agent-backend unit tests (pytest)"
  (cd "$BACKEND_DIR" && "$BACKEND_VENV/bin/pytest" -q)
}

cmd_faults() {
  log "Applying demo-faults.yaml to namespace demo"
  kubectl apply -f "$BACKEND_DIR/scripts/demo-faults.yaml"
  log "Waiting 20s for demo pods to hit their expected states (Running / Pending / ImagePullBackOff / CrashLoopBackOff)"
  sleep 20
  kubectl get pods -n demo
}

cmd_tools() {
  ensure_backend_venv
  log "Testing all 7 read-only K8s tools (no LLM call)"
  (cd "$BACKEND_DIR" && "$BACKEND_VENV/bin/python" scripts/try_tools.py --namespace demo)
}

cmd_react() {
  local dep=${1:-bravo}
  local tier=${2:-cheap}
  load_env
  ensure_backend_venv
  log "Running ReAct diagnosis on deployment '$dep' with tier '$tier'"
  (cd "$BACKEND_DIR" && "$BACKEND_VENV/bin/python" scripts/try_react.py --deployment "$dep" --tier "$tier")
}

cmd_bedrock() {
  load_env
  ensure_backend_venv
  log "Running Bedrock capability smoke test (scripts/smoke_bedrock.py)"
  "$BACKEND_VENV/bin/python" "$ROOT/scripts/smoke_bedrock.py"
}

cmd_ui() {
  ensure_ui_venv
  log "Starting Streamlit dashboard in MOCK mode (DASHBOARD_MOCK=1)"
  warn "Note: agent-backend/app/main.py is not implemented yet, so DASHBOARD_MOCK=0 will not work yet."
  ok "Dashboard URL: http://127.0.0.1:8501  (Ctrl+C to stop)"
  ok "LiteLLM UI:    http://127.0.0.1:4000/ui  (user: admin / password: LITELLM_MASTER_KEY)"
  ok "Qdrant UI:     http://127.0.0.1:6333/dashboard"
  (cd "$UI_DIR" && exec env DASHBOARD_MOCK=1 "$UI_VENV/bin/streamlit" run app.py --server.address 127.0.0.1 --server.port 8501)
}

cmd_clean_faults() {
  log "Removing demo-faults.yaml from namespace demo"
  kubectl delete -f "$BACKEND_DIR/scripts/demo-faults.yaml" --ignore-not-found
}

cmd_down() {
  log "Stopping Docker Compose services (keeping Postgres & Qdrant volumes)"
  (cd "$INFRA_DIR" && docker compose down)
}

# ---- Parse arguments ----
CMD="${1:-all}"
shift || true

SKIP_LLM=0
WITH_BEDROCK=0
NO_UI=0
REACT_DEP="bravo"
REACT_TIER="cheap"

if [ "$CMD" = "all" ]; then
  while [ $# -gt 0 ]; do
    case "$1" in
      --skip-llm)      SKIP_LLM=1 ;;
      --with-bedrock)  WITH_BEDROCK=1 ;;
      --no-ui)         NO_UI=1 ;;
      --deployment)    shift; REACT_DEP="${1:-}" ;;
      --tier)          shift; REACT_TIER="${1:-}" ;;
      -h|--help)       usage; exit 0 ;;
      *) die "Unknown option: $1 (run with 'help' for usage)" ;;
    esac
    shift || true
  done
fi

case "$CMD" in
  all)
    cmd_infra
    cmd_smoke
    cmd_tests
    cmd_faults
    cmd_tools
    if [ "$WITH_BEDROCK" -eq 1 ]; then
      cmd_bedrock
    fi
    if [ "$SKIP_LLM" -eq 0 ]; then
      cmd_react "$REACT_DEP" "$REACT_TIER"
    else
      warn "Skipping ReAct LLM diagnosis (--skip-llm)"
    fi
    if [ "$NO_UI" -eq 0 ]; then
      cmd_ui
    else
      log "All automated checks finished (--no-ui)"
      echo "  Start dashboard later: bash scripts/start-all.sh ui"
      echo "  LiteLLM UI:            http://127.0.0.1:4000/ui"
      echo "  Qdrant dashboard:      http://127.0.0.1:6333/dashboard"
    fi
    ;;
  infra)        cmd_infra ;;
  smoke)        cmd_smoke ;;
  tests)        cmd_tests ;;
  faults)       cmd_faults ;;
  tools)        cmd_tools ;;
  react)        cmd_react "${1:-bravo}" "${2:-cheap}" ;;
  bedrock)      cmd_bedrock ;;
  ui)           cmd_ui ;;
  clean-faults) cmd_clean_faults ;;
  down)         cmd_down ;;
  help|-h|--help) usage ;;
  *) die "Unknown command: $CMD (run with 'help' for usage)" ;;
esac
