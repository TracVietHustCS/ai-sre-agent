#!/usr/bin/env bash
# Kiểm tra nhanh nền hạ tầng: k3s, Qdrant, LiteLLM (và gọi thử model cheap, strong).
# Chạy riêng được bất cứ lúc nào: bash smoke-test.sh
set -uo pipefail
cd "$(dirname "$0")"
set -a; . ./.env; set +a

pass=0; fail=0
ok()  { printf '  \033[32m✓\033[0m %s\n' "$*"; pass=$((pass+1)); }
bad() { printf '  \033[31m✗\033[0m %s\n' "$*"; fail=$((fail+1)); }

echo "Kubernetes (k3s)"
if kubectl get nodes 2>/dev/null | grep -q " Ready "; then ok "node Ready"; else bad "node chưa Ready"; fi
if kubectl get namespace demo >/dev/null 2>&1; then ok "namespace demo"; else bad "thiếu namespace demo"; fi
if kubectl auth can-i create deployments -n demo >/dev/null 2>&1; then ok "kubeconfig có quyền tạo deployment"; else bad "kubeconfig thiếu quyền"; fi

echo "Qdrant"
if curl -sf http://127.0.0.1:6333/readyz >/dev/null; then ok "readyz"; else bad "Qdrant không phản hồi"; fi

echo "LiteLLM"
if curl -sf http://127.0.0.1:4000/health/liveliness >/dev/null; then ok "liveliness"; else bad "LiteLLM không phản hồi (xem: docker compose logs litellm)"; fi
models=$(curl -sf http://127.0.0.1:4000/v1/models -H "Authorization: Bearer $LITELLM_MASTER_KEY" || true)
for m in cheap strong; do
  if echo "$models" | grep -q "\"$m\""; then ok "model $m có trong config"; else bad "không thấy model $m"; fi
done

for m in cheap strong; do
  resp=$(curl -s --max-time 60 http://127.0.0.1:4000/v1/chat/completions \
    -H "Authorization: Bearer $LITELLM_MASTER_KEY" -H "Content-Type: application/json" \
    -d "{\"model\":\"$m\",\"max_tokens\":1024,\"messages\":[{\"role\":\"user\",\"content\":\"Reply with the single word: pong\"}]}")
  if echo "$resp" | grep -qi '"content"'; then
    ok "gọi $m: $(echo "$resp" | python3 -c 'import sys,json; print(json.load(sys.stdin)["choices"][0]["message"]["content"].strip()[:40])' 2>/dev/null)"
  else
    bad "gọi $m lỗi: $(echo "$resp" | head -c 200)"
  fi
done

echo
echo "Kết quả: $pass đạt, $fail lỗi"
[ "$fail" -eq 0 ]
