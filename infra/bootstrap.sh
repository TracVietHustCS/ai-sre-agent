#!/usr/bin/env bash
# Dựng nền hạ tầng bên trong Docker sandbox (hoặc bất kỳ máy Linux nào có Docker):
#   1. Cài và chạy k3s (Kubernetes gọn nhẹ, chạy thẳng trên VM, không qua Docker)
#   2. Chép kubeconfig ra ~/.kube/config, tạo namespace demo
#   3. docker compose up: Postgres, Qdrant, LiteLLM
#   4. Chờ các dịch vụ mở port rồi chạy smoke-test.sh
# Chạy lại nhiều lần vẫn an toàn.
set -euo pipefail
cd "$(dirname "$0")"

SUDO=""; [ "$(id -u)" -ne 0 ] && SUDO="sudo"
log() { printf '\n\033[1;34m==> %s\033[0m\n' "$*"; }
die() { printf '\n\033[1;31m✗ %s\033[0m\n' "$*"; exit 1; }

# ---------- 0. kiểm tra đầu vào ----------
[ -f .env ] || die "Thiếu .env. Chạy: cp .env.example .env rồi điền key."
command -v docker >/dev/null || die "Không thấy docker."
docker compose version >/dev/null 2>&1 || die "Không thấy docker compose."

# ---------- 1. k3s ----------
K3S_ARGS="--write-kubeconfig-mode 644 --disable traefik --disable servicelb"
if ! command -v k3s >/dev/null; then
  log "Cài k3s"
  if [ -d /run/systemd/system ]; then
    curl -sfL https://get.k3s.io | INSTALL_K3S_EXEC="$K3S_ARGS" $SUDO sh -
  else
    # Không có systemd: chỉ cài binary, tự chạy server ở bước dưới
    curl -sfL https://get.k3s.io | INSTALL_K3S_SKIP_ENABLE=true INSTALL_K3S_SKIP_START=true $SUDO sh -
  fi
fi

if ! $SUDO k3s kubectl get --raw=/readyz >/dev/null 2>&1; then
  if [ -d /run/systemd/system ]; then
    $SUDO systemctl start k3s
  else
    log "Chạy k3s server ở nền (không có systemd), log tại /var/log/k3s.log"
    $SUDO sh -c "nohup k3s server $K3S_ARGS > /var/log/k3s.log 2>&1 &"
  fi
fi

log "Chờ node Kubernetes Ready (tối đa 3 phút)"
for i in $(seq 1 90); do
  if $SUDO k3s kubectl get nodes 2>/dev/null | grep -q " Ready "; then break; fi
  [ "$i" -eq 90 ] && die "k3s chưa Ready. Xem: sudo journalctl -u k3s hoặc /var/log/k3s.log"
  sleep 2
done
$SUDO k3s kubectl get nodes

mkdir -p "$HOME/.kube"
$SUDO cat /etc/rancher/k3s/k3s.yaml > "$HOME/.kube/config"
chmod 600 "$HOME/.kube/config"
command -v kubectl >/dev/null || $SUDO ln -sf "$(command -v k3s)" /usr/local/bin/kubectl
kubectl get namespace demo >/dev/null 2>&1 || kubectl create namespace demo

# ---------- 2. docker compose ----------
log "Khởi động Postgres, Qdrant, LiteLLM"
docker compose pull --quiet
docker compose up -d

wait_port() {  # chờ một port TCP mở, không dùng docker exec
  local name=$1 port=$2
  for i in $(seq 1 60); do
    if (exec 3<>"/dev/tcp/127.0.0.1/$port") 2>/dev/null; then echo "  ✓ $name :$port"; return 0; fi
    sleep 2
  done
  docker compose logs --tail 30 "$name"
  die "$name không mở port $port"
}
log "Chờ các dịch vụ mở port"
wait_port postgres 5432
wait_port qdrant 6333
wait_port litellm 4000

# ---------- 3. kiểm tra ----------
#bash ./smoke-test.sh
