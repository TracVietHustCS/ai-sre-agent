# infra: nền hạ tầng

Bước đầu tiên của dự án: dựng những thành phần **dùng image có sẵn, chưa cần code của dự án**. Backend agent và dashboard sẽ thêm vào `docker-compose.yml` ở bước sau.

```
Docker sandbox "sre-poc"  (hoặc một máy Linux có Docker)
│
├── k3s                     Kubernetes chạy thẳng trên VM: nơi tạo lỗi và để agent sửa
│
└── docker compose
    ├── postgres  :5432     checkpoint LangGraph (DB "agent") + log chi phí LiteLLM (DB "litellm")
    ├── qdrant    :6333     vector DB cho RAG và memory, dashboard tại /dashboard
    └── litellm   :4000     gateway LLM, hai tên ảo: cheap và strong
```

Các port chỉ mở trên `127.0.0.1`, không lộ ra ngoài.

## Vì sao k3s mà không phải kind

Tài liệu Docker Sandboxes ghi một giới hạn của **cloud sandbox**: khi chạy Docker bên trong, `docker exec` có thể chạy vào filesystem của VM thay vì container đích, kéo theo `docker compose exec` và healthcheck cũng sai. kind cài Kubernetes bằng `docker exec` vào container node nên dễ hỏng. k3s chạy thẳng trên VM nên không đi qua đường đó.

Cũng vì lý do này, compose **không dùng healthcheck** và `bootstrap.sh` kiểm tra dịch vụ bằng cách mở port TCP thay vì `docker exec`.

## Chạy trên Docker cloud sandbox

Trên máy của bạn:

```bash
sbx login
sbx --cloud diagnose
sbx --cloud create --name sre-poc --cpus 4 --memory 8g --ttl 2h --on-timeout stop shell
sbx --cloud exec -it sre-poc bash
```

Bên trong sandbox:

```bash
git clone https://github.com/TracVietHustCS/ai-sre-agent.git && cd ai-sre-agent/infra
cp .env.example .env && nano .env        # điền mật khẩu Postgres, LITELLM_MASTER_KEY, key AWS của bạn
# litellm/config.yaml đã trỏ cheap/strong sang Amazon Bedrock (docs/design/bedrock.md)
bash bootstrap.sh
```

`bootstrap.sh` chạy lại nhiều lần vẫn an toàn. Kết thúc bằng `smoke-test.sh`, kết quả mong đợi:

```
Kubernetes (k3s)
  ✓ node Ready
  ✓ namespace demo
  ✓ kubeconfig có quyền tạo deployment
Qdrant
  ✓ readyz
LiteLLM
  ✓ liveliness
  ✓ model cheap có trong config
  ✓ model strong có trong config
  ✓ gọi cheap: pong
  ✓ gọi strong: pong
Kết quả: 9 đạt, 0 lỗi
```

### Mạng của sandbox

Sandbox chặn mọi domain chưa được cho phép. Cần mở cho:

| Để làm gì | Domain |
|---|---|
| Clone repo | `github.com` |
| Cài k3s | `get.k3s.io`, `github.com`, `objects.githubusercontent.com` (binary k3s tải từ GitHub releases) |
| Kéo image | Docker Hub (`registry-1.docker.io`, `auth.docker.io`, `production.cloudflare.docker.com`), `ghcr.io`, `pkg-containers.githubusercontent.com` |
| Gọi LLM | Amazon Bedrock: `bedrock-runtime.us-east-1.amazonaws.com`. Nếu dùng nhà cung cấp khác: `generativelanguage.googleapis.com`, `api.anthropic.com` |

Cách thêm domain: xem lệnh network policy của cloud trong tài liệu (`sbx --cloud ...`). Nếu `bootstrap.sh` dừng ở bước cài k3s hay kéo image, thường là do thiếu domain ở bảng trên.

### Tiết kiệm credit

- Sandbox tự dừng sau thời gian `--ttl`. Gia hạn: `sbx --cloud ttl +1h sre-poc`.
- Không dùng thì dừng: `sbx --cloud stop sre-poc`. Dữ liệu vẫn còn.
- Tiền gọi LLM tính riêng, không trừ vào credit của Docker.

## Chạy trên máy Linux thường

Cần Docker có compose plugin và quyền sudo. Các bước giống hệt phần "Bên trong sandbox".

## LiteLLM với Amazon Bedrock

> Cách Bedrock nối vào LiteLLM (luồng request, key, đọc `config.yaml`, đổi model): [`docs/design/litellm-bedrock.md`](../docs/design/litellm-bedrock.md).

- `cheap` = Nova Micro, `strong` = gpt-oss-120b; khi lỗi tự chuyển sang `cheap-backup` (Nova Lite) / `strong-backup` (Nova 2 Lite).
- `embed` = Titan Text Embeddings V2 (text → vector 1024 chiều), gọi qua `/v1/embeddings`.
- Key AWS là **key riêng của bạn** (người phụ trách Bedrock gửi riêng). Không gửi lại cho ai, không commit, không dán vào chat nhóm.
- `max_budget: 2.5` USD mỗi 30 ngày trên máy bạn; vượt là LiteLLM chặn.

### Bắt đầu (thành viên mới, khoảng 10 phút)

1. **Nhận key:** bạn được gửi riêng một file `<tên>.env` có 2 dòng `AWS_ACCESS_KEY_ID` và `AWS_SECRET_ACCESS_KEY`.
2. **Tạo `.env`:**
   ```bash
   cd infra
   cp .env.example .env
   chmod 600 .env
   ```
   Mở `.env`, thay 2 dòng `AWS_...` bằng 2 dòng trong file được gửi. Đổi `LITELLM_MASTER_KEY` và mật khẩu Postgres thành chuỗi ngẫu nhiên của riêng bạn, ví dụ `echo "sk-$(openssl rand -hex 24)"`.
3. **Chạy LiteLLM:**
   ```bash
   docker compose up -d postgres litellm
   curl -s http://127.0.0.1:4000/health/liveliness     # chờ đến khi in "I'm alive!"
   ```
   Lần đầu kéo image khoảng 3,7 GB; chậm thì xem mục "Kéo image LiteLLM chậm" bên dưới.
4. **Thử một câu:**
   ```bash
   set -a; . ./.env; set +a
   curl -s http://127.0.0.1:4000/v1/chat/completions \
     -H "Authorization: Bearer $LITELLM_MASTER_KEY" -H 'Content-Type: application/json' \
     -d '{"model":"cheap","messages":[{"role":"user","content":"What is 17 + 25?"}]}' | jq -r '.choices[0].message.content'
   ```
5. **Giao diện web:** mở http://127.0.0.1:4000/ui, đăng nhập `admin` / giá trị `LITELLM_MASTER_KEY`. Mục **Logs** xem token và chi phí từng lượt.

**Dùng trong code (LangChain):**

```python
from langchain_openai import ChatOpenAI
llm = ChatOpenAI(model="strong", base_url="http://127.0.0.1:4000/v1",
                 api_key=os.environ["LITELLM_MASTER_KEY"], temperature=0, max_tokens=1024)
```

Lưu ý khi viết agent (đã đo ở Bước 4, chi tiết trong [`docs/design/bedrock.md`](../docs/design/bedrock.md)):

- Critic dùng `strong` + `with_structured_output(Schema, method="json_schema")`.
- Không dựa vào `tool_choice` ép một tool cụ thể với `strong` (gpt-oss bỏ qua). Cần chắc chắn gọi tool nào thì chỉ `bind_tools` tool đó.
- `strong` là model reasoning: để `max_tokens` từ 1024 trở lên, và yêu cầu trả lời ngắn trong prompt để tiết kiệm token.

**Lỗi hay gặp:**

| Lỗi | Nguyên nhân / cách xử lý |
|---|---|
| `401` / `Authentication Error` | Sai `LITELLM_MASTER_KEY` trong header |
| `AccessDeniedException` từ Bedrock | Sai key AWS, hoặc gọi model ngoài 5 model được phép |
| `Budget has been exceeded` | Hết $2,5 / 30 ngày trên máy bạn; báo người phụ trách Bedrock |
| Câu trả lời của `strong` rỗng | `max_tokens` quá nhỏ, tăng lên |
| Lộ key (lỡ commit, dán vào chat) | Báo ngay người phụ trách Bedrock để đổi key |

**Kiểm tra nhanh LiteLLM + Bedrock** (chat, tool calling, streaming, JSON cho Critic trên 4 model chat, tốn dưới $0,05): xem đầu file [`scripts/smoke_bedrock.py`](../scripts/smoke_bedrock.py).

**Chạy eval:** dùng cấu hình không fallback, để mỗi lượt chắc chắn chạy đúng model được chọn:

```bash
LITELLM_CONFIG=config.eval.yaml docker compose up -d litellm   # bật cấu hình eval
docker compose up -d litellm                                  # quay lại cấu hình thường
```

**Kéo image LiteLLM chậm:** image khoảng 3,7 GB. Nếu kéo từ `ghcr.io` quá chậm, kéo bản giống hệt trên Docker Hub rồi đặt lại tên:

```bash
docker pull litellm/litellm:main-stable
docker tag litellm/litellm:main-stable ghcr.io/berriai/litellm:main-stable
```

## Lệnh hay dùng

```bash
docker compose ps                     # trạng thái
docker compose logs -f litellm        # xem log (dùng logs, không dùng exec)
bash smoke-test.sh                    # kiểm tra lại
kubectl get pods -A                   # pod trên k3s
docker compose down                   # dừng, giữ dữ liệu
docker compose down -v                # dừng và xoá dữ liệu Postgres, Qdrant
```

## Bước tiếp theo

1. Đóng gói backend agent (LangGraph + classifier + router) thành image, bỏ comment khối `agent-backend` trong `docker-compose.yml`. Agent gọi LLM qua `http://127.0.0.1:4000/v1` với `LITELLM_MASTER_KEY`.
2. Thêm `frontend` (dashboard Streamlit), publish port để demo: `sbx --cloud port publish sre-poc 8501`. URL này công khai, chỉ publish khi demo.

## Giới hạn và điểm chưa kiểm chứng

- Chưa chạy thử trong Docker sandbox thật. Phần cần xác nhận lần đầu: k3s khởi động được trong VM của sandbox, các domain ở bảng mạng là đủ.
- Tag image (`qdrant/qdrant:v1.13.4`, `litellm:main-stable`) nên ghim lại theo phiên bản thật sự kéo được.
- Tên model trong `litellm/config.yaml` là ví dụ, kiểm tra lại trên trang của nhà cung cấp.
