# AI SRE Agent — Dashboard Interface (`agent-interface`)

Giao diện Streamlit cho **AI SRE Agent for Kubernetes**. Dashboard hỗ trợ mock mode, gửi yêu cầu điều tra đến FastAPI backend, hiển thị các bước/bằng chứng backend trả về và gửi quyết định duyệt, từ chối hoặc góp ý.

## Chạy cục bộ (Mock mode — không cần backend/Kubernetes)

```bash
cd agent-interface
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt

DASHBOARD_MOCK=1 streamlit run app.py
```

Mở http://localhost:8501. Danh sách Pod, tạo/dọn ca lỗi và quyết định trong mock mode đều dùng dữ liệu mô phỏng trong bộ nhớ. **Mô phỏng duyệt** chỉ cập nhật trạng thái giả lập; nó không áp dụng remediation lên Kubernetes.

## Kết nối FastAPI (không cần dashboard truy cập Kubernetes)

Chạy backend theo hướng dẫn của `agent-backend`, sau đó chạy dashboard ở chế độ API-only:

```bash
DASHBOARD_MOCK=0 DASHBOARD_USE_KUBE=0 AGENT_BACKEND_URL=http://127.0.0.1:8000 streamlit run app.py
```

Trong chế độ này, nhập namespace thủ công rồi chat với agent. Backend hiện không cung cấp API liệt kê namespace/Pod, tạo kịch bản lỗi hoặc dọn dẹp; các chức năng đó không được giả lập trong live mode. Kết quả điều tra, proposal, trạng thái và các bước hiển thị chỉ lấy từ phản hồi thật của backend.

**Lưu ý an toàn:** nếu backend có quyền truy cập cluster, nút duyệt gửi quyết định thật. Backend chỉ áp dụng thay đổi sau khi người dùng duyệt và đi qua guards, nhưng thao tác có thể sửa cluster. Chỉ thử quy trình duyệt với cluster mô phỏng/loại bỏ được.

## Chế độ dashboard đọc/ghi Kubernetes trực tiếp

Khi `DASHBOARD_MOCK=0` và `DASHBOARD_USE_KUBE=1` (mặc định), bảng Pod, tạo lỗi demo và dọn dẹp dùng `kubeconfig` trực tiếp. Những thao tác này có thể thay đổi cluster; không dùng với cluster thật khi chỉ đang kiểm thử giao diện.

## API FastAPI hiện có

`LiveBackendClient` chỉ gọi các endpoint đã có trong `agent-backend`:

| Method | Endpoint | Request | Ý nghĩa |
|---|---|---|---|
| `GET` | `/healthz` | — | Kiểm tra backend |
| `POST` | `/api/query` | `{"thread_id", "query", "namespace"}` | Chạy điều tra mới đến khi cần duyệt hoặc kết thúc |
| `POST` | `/api/decision` | `{"thread_id", "decision", "feedback"}` | Tiếp tục ca đang chờ: `approve`, `reject` hoặc `feedback` |

Phản hồi AgentResponse có status `awaiting_approval`, `completed`, `rejected`, `escalated` hoặc `error`. Các bước bao gồm ReAct tool calls và observations khi backend trả về. Proposal chỉ có mặt khi backend đang chờ duyệt; trạng thái hoàn tất phản ánh kết quả thực tế của backend, không phải giả định từ giao diện.

### Thành phần AI hiện có và giới hạn

- ReAct dùng các công cụ đọc để điều tra; thao tác ghi là luồng riêng, có approval và guards.
- Classifier và ML router chưa được bật; backend chọn model tier qua cấu hình mặc định.
- Critic và RAG chưa được triển khai. Giao diện đánh dấu các kết quả này là không khả dụng, không tự tạo quyết định critic hay nguồn RAG.
