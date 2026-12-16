# AI SRE Agent — Dashboard Interface (`agent-interface`)

Giao diện Streamlit cho **AI SRE Agent for Kubernetes**, hỗ trợ theo dõi trạng thái pod, tạo ca lỗi demo, chat với agent, hiển thị thông số AI (**Issue Classifier**, **ML Router**, **Critic**, **RAG**, **Token & Cost**), và quy trình duyệt **Human-in-the-loop**.

## Chạy cục bộ (Chế độ giả lập — không cần backend/kind)

```bash
cd agent-interface
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt

DASHBOARD_MOCK=1 streamlit run app.py
```

Mở http://localhost:8501.

## Chạy kết nối với Kubernetes thật (`kind` / `k3s`) và `agent-backend`

Khi `DASHBOARD_MOCK=0`, bảng Pod (liệt kê, tạo lỗi demo theo `agent-backend/scripts/demo-faults.yaml`, dọn dẹp theo label `created-by=sre-dashboard`) đọc/ghi **trực tiếp qua `kubeconfig` (`~/.kube/config`)**, còn phần Chat gọi FastAPI `agent-backend`:

```bash
DASHBOARD_MOCK=0 AGENT_BACKEND_URL=http://127.0.0.1:8000 streamlit run app.py
```

Hoặc dùng qua Docker (port `8501` để khớp với `infra/docker-compose.yml`):

```bash
docker build -t ai-sre-interface .
docker run -p 8501:8501 -e DASHBOARD_MOCK=1 ai-sre-interface
```

## Hợp đồng API với `agent-backend` (FastAPI)

Khi `DASHBOARD_MOCK=0`, `client.py` gọi các endpoint sau:

| Method | Endpoint | Request | Response chính |
|---|---|---|---|
| `GET` | `/api/namespaces` | — | `{"namespaces": ["demo", "default"]}` |
| `GET` | `/api/scenarios` | — | `{"scenarios": [{"key", "label", "category", "description"}]}` |
| `GET` | `/api/pods?namespace=demo` | query `namespace` | `{"pods": [{"name", "namespace", "status", "health", "ready", "restarts", "age"}]}` |
| `POST` | `/api/inject` | `{"namespace", "scenario"}` | `{"pod": {...}}` |
| `POST` | `/api/cleanup` | `{"namespace"}` | `{"removed": 2}` |
| `POST` | `/api/query` | `{"thread_id", "query", "namespace"}` | `AgentResponse` (xem bên dưới) |
| `POST` | `/api/decision` | `{"thread_id", "decision": "approve"\|"reject"\|"feedback", "feedback": "..."}` | `AgentResponse` |

### Schema `AgentResponse`

```json
{
  "thread_id": "u1-c8beea38",
  "status": "awaiting_approval",
  "message": "Đề xuất sửa, đang chờ duyệt:",
  "steps": [
    {
      "node": "route",
      "title": "Route: Issue Classifier + ML Router",
      "detail": "...",
      "tool_name": "classify_issue",
      "duration_ms": 38
    }
  ],
  "proposal": {
    "root_cause": "Container bị kill vì vượt memory limit 48Mi...",
    "fix_summary": "Tăng memory limit của Deployment lên 256Mi.",
    "action_preview": "patch_deployment_resources(...)",
    "target_pod": "auth-438c-w5gxn-1cvrf"
  },
  "ai_context": {
    "classifier_label": "OOM_KILLED",
    "classifier_confidence": 0.94,
    "router_tier": "cheap → strong",
    "router_score": 0.91,
    "critic_status": "approved",
    "critic_note": "...",
    "rag_sources": ["runbooks/oom-killed-remediation.md"]
  },
  "usage": {
    "prompt_tokens": 1420,
    "completion_tokens": 410,
    "total_tokens": 1830,
    "cost_usd": 0.0014
  }
}
```
