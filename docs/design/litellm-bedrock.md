# LiteLLM nối với Amazon Bedrock

> Đọc trong khoảng 10 phút. Giải thích Bedrock được nối vào LiteLLM thế nào, sửa ở đâu khi cần đổi model, và cách kiểm tra. Cập nhật 2026-12-13.
>
> Liên quan: thiết kế và chi phí [`bedrock.md`](bedrock.md), cách dùng cho thành viên [`infra/README.md`](../../infra/README.md), quyền AWS [`infra/aws-bedrock/README.md`](../../infra/aws-bedrock/README.md).

## 1. Bức tranh

```
agent-backend (LangChain ChatOpenAI)
   │  POST /v1/chat/completions   model="cheap" | "strong"
   │  Authorization: Bearer $LITELLM_MASTER_KEY
   ▼
LiteLLM proxy  (Docker, 127.0.0.1:4000, mỗi người một bản trên máy mình)
   │  1. tra "tên ảo" trong model_list  →  model Bedrock thật
   │  2. đổi request kiểu OpenAI  →  Bedrock Converse API
   │  3. ký request bằng key AWS của người đó (từ infra/.env)
   │  4. ghi token + chi phí vào Postgres, chặn khi vượt max_budget
   ▼
Amazon Bedrock (us-east-1, tài khoản AWS của đồ án)
   │  IAM policy chỉ cho gọi đúng 5 model
   ▼
Nova Micro / gpt-oss-120b / Nova Lite / Nova 2 Lite / Titan Embed V2
```

**Ý chính:** agent chỉ biết hai tên `cheap` và `strong`, và nói chuyện bằng API kiểu OpenAI. Mọi chi tiết Bedrock (model ID, region, key, giá) nằm trong **một file** `infra/litellm/config.yaml`. Đổi model hay đổi nhà cung cấp thì không sửa code agent.

## 2. Bảng model

| Tên ảo | Model Bedrock (chuỗi trong config) | Giá vào / ra mỗi 1M token | Dùng cho |
|---|---|---|---|
| `cheap` | `bedrock/converse/amazon.nova-micro-v1:0` | $0,035 / $0,14 | Ca dễ, bước đơn giản |
| `strong` | `bedrock/converse/openai.gpt-oss-120b-1:0` | $0,15 / $0,60 | Ca khó, Critic |
| `cheap-backup` | `bedrock/converse/amazon.nova-lite-v1:0` | $0,06 / $0,24 | Tự động khi `cheap` lỗi |
| `strong-backup` | `bedrock/converse/global.amazon.nova-2-lite-v1:0` | $0,30 / $2,50 | Tự động khi `strong` lỗi |
| `embed` | `bedrock/amazon.titan-embed-text-v2:0` | $0,02 / không tính | Text → vector 1024 chiều (RAG), gọi qua `/v1/embeddings` |

Lý do chọn: [`bedrock.md`](bedrock.md), mục "Thay đổi so với thiết kế ban đầu".

## 3. Key đi từ đâu đến đâu

| Key | Ai tạo | Nằm ở đâu | Dùng để |
|---|---|---|---|
| Key AWS (`AWS_ACCESS_KEY_ID`, `AWS_SECRET_ACCESS_KEY`) | Terraform (`infra/aws-bedrock`), mỗi người một IAM user riêng | `infra/.env` trên máy từng người | LiteLLM ký request gửi Bedrock |
| `LITELLM_MASTER_KEY` | Mỗi người tự đặt (`sk-` + chuỗi ngẫu nhiên) | `infra/.env` | Agent / curl gọi LiteLLM |

Đường đi: `infra/.env` → `env_file: .env` trong `docker-compose.yml` → biến môi trường của container → `os.environ/AWS_ACCESS_KEY_ID` trong `config.yaml`. Không có key nào nằm trong repo.

Key AWS mỗi người riêng nên lộ key nào thì chỉ cần thu hồi key đó (`terraform apply -replace`, xem README của `aws-bedrock`).

## 4. Đọc `config.yaml`

Một khối model:

```yaml
- model_name: strong                                   # tên ảo agent gọi
  litellm_params:
    model: bedrock/converse/openai.gpt-oss-120b-1:0    # nhà cung cấp / API / model ID
    aws_region_name: us-east-1
    aws_access_key_id: os.environ/AWS_ACCESS_KEY_ID    # đọc từ biến môi trường
    aws_secret_access_key: os.environ/AWS_SECRET_ACCESS_KEY
    input_cost_per_token: 0.00000015                   # $0,15 / 1M
    output_cost_per_token: 0.0000006                   # $0,60 / 1M
```

- **`bedrock/converse/`**: dùng Converse API của Bedrock, API chung cho mọi model, có tool calling và streaming. Không dùng `bedrock/<id>` kiểu cũ, trừ `embed`: Converse chỉ dành cho chat.
- **Tiền tố `global.`** (ở `strong-backup`): đây là *inference profile*. AWS tự chọn region còn trống để chạy, đổi lại IAM cần thêm quyền (Terraform đã lo).
- **Giá khai báo tay**: LiteLLM có thể chưa biết giá model mới. Thiếu giá thì chi phí ghi là 0 và `max_budget` mất tác dụng, nên **thêm model nào cũng phải điền giá**. Giá lấy từ trang giá Bedrock, đơn vị USD/token (giá mỗi 1M chia 1.000.000).

Phần cài đặt chung:

| Thiết lập | Giá trị | Ý nghĩa |
|---|---|---|
| `router_settings.num_retries` | 2 | Lỗi tạm thời thì thử lại cùng model 2 lần |
| `router_settings.fallbacks` | `cheap → cheap-backup`, `strong → strong-backup` | Thử lại vẫn lỗi thì chuyển sang model dự phòng **cùng hạng**, để không lẫn rẻ/mạnh |
| `general_settings.master_key` | `os.environ/LITELLM_MASTER_KEY` | Không có key này thì LiteLLM trả 401 |
| `litellm_settings.drop_params` | `true` | Model không hỗ trợ tham số nào thì bỏ tham số đó, thay vì báo lỗi |
| `litellm_settings.max_budget` | 2,5 USD / 30 ngày | Hạn mức trên **mỗi máy**; vượt là LiteLLM chặn |

Lớp bảo vệ chi phí thứ hai nằm ở AWS: Budget $15/tháng cho cả tài khoản, gửi email cảnh báo ở mức 50%, 80%, 100%.

**`config.eval.yaml`**: giống hệt `config.yaml` nhưng **không có `fallbacks`**, để khi chạy eval mỗi lượt chắc chắn chạy đúng model được chọn. Chọn file bằng biến `LITELLM_CONFIG` (xem `infra/README.md`).

## 5. Gọi từ agent

```python
import os
from langchain_openai import ChatOpenAI

llm = ChatOpenAI(
    model="strong",                                   # hoặc "cheap"
    base_url="http://127.0.0.1:4000/v1",
    api_key=os.environ["LITELLM_MASTER_KEY"],
    temperature=0,
    max_tokens=1024,
)
```

Điều đã đo ở Bước 4 ([`bedrock.md`](bedrock.md), 23 PASS / 1 WARN / 0 FAIL):

- Tool calling, nhiều lượt tool, streaming: chạy tốt trên cả 4 model.
- **Critic:** dùng `strong` + `llm.with_structured_output(Schema, method="json_schema")`. Đo 10 lần đúng 10/10; cách `function_calling` chỉ 8/10.
- **Không dựa vào `tool_choice` ép một tool cụ thể với `strong`:** gpt-oss-120b bỏ qua (gọi thẳng Bedrock cũng vậy). Cần chắc chắn gọi tool nào thì chỉ `bind_tools` đúng tool đó.
- **`strong` là model reasoning:** cần `max_tokens` đủ lớn (từ 1024), quá nhỏ thì hết token cho phần "suy nghĩ" và trả về rỗng. Trả lời tự do của nó dài, nên yêu cầu ngắn gọn trong prompt.

## 6. Đổi hoặc thêm model

Ví dụ đổi `cheap` sang Nova Lite. Phải sửa **cả hai phía**, nếu không Bedrock sẽ trả `AccessDeniedException`:

1. **Quyền AWS** (người giữ tài khoản AWS): thêm model ID vào `foundation_models` (hoặc `global_profile_models` nếu có tiền tố `global.`) trong `infra/aws-bedrock/variables.tf`, rồi `terraform plan` và `terraform apply`. Chỉ policy thay đổi, key giữ nguyên.
2. **LiteLLM:** sửa `model` và giá trong **cả** `config.yaml` **và** `config.eval.yaml`.
3. Mỗi người: `git pull` rồi `docker compose up -d --force-recreate litellm`.
4. Kiểm tra: chạy `scripts/smoke_bedrock.py` (mục 7).
5. Cập nhật bảng model trong file này và trong `bedrock.md`.

Model của bên thứ ba (Anthropic Claude, Meta Llama...) có thể cần đăng ký qua AWS Marketplace và có thể "not available" với một số tài khoản. Gọi thử trực tiếp bằng `aws bedrock-runtime converse` trước khi đưa vào config.

## 7. Kiểm tra

```bash
cd infra
set -a; . ./.env; set +a
H="Authorization: Bearer $LITELLM_MASTER_KEY"

curl -s http://127.0.0.1:4000/health/liveliness                          # "I'm alive!"
curl -s http://127.0.0.1:4000/v1/models -H "$H" | jq -r '.data[].id'     # 5 tên ảo
curl -s http://127.0.0.1:4000/global/spend -H "$H"                       # đã tiêu bao nhiêu / max_budget
```

Kiểm tra `embed` (kết quả đúng là `1024`, số chiều của vector):

```bash
curl -s http://127.0.0.1:4000/v1/embeddings -H "$H" -H "Content-Type: application/json" \
  -d '{"model":"embed","input":"pod ImagePullBackOff"}' | jq '.data[0].embedding | length'
```

Kiểm tra đầy đủ (chat, tool, nhiều lượt, streaming, JSON Critic trên 4 model; tốn dưới $0,05): xem đầu file [`scripts/smoke_bedrock.py`](../../scripts/smoke_bedrock.py).

Giao diện web: http://127.0.0.1:4000/ui, đăng nhập `admin` / `LITELLM_MASTER_KEY`. Mục **Logs** cho biết từng lượt gọi model thật nào, bao nhiêu token, tốn bao nhiêu, có fallback không.

## 8. Lỗi hay gặp

| Lỗi | Nguyên nhân | Cách xử lý |
|---|---|---|
| `401 Authentication Error` | Sai hoặc thiếu `LITELLM_MASTER_KEY` | Kiểm tra header `Authorization` |
| `AccessDeniedException ... not authorized` | Key AWS sai, hoặc model chưa có trong IAM policy | Kiểm tra `.env`; thêm model ở mục 6, bước 1 |
| `AccessDeniedException ... not available for this account` | AWS không mở model đó cho tài khoản | Chọn model khác (đã gặp với Claude Haiku 5.5) |
| `Budget has been exceeded` | Hết `max_budget` trên máy | Báo người phụ trách Bedrock |
| Chi phí ghi 0 | Thiếu `input_cost_per_token` / `output_cost_per_token` | Điền giá trong config |
| `strong` trả về rỗng | `max_tokens` quá nhỏ | Tăng `max_tokens` |
| Đổi config mà không thấy tác dụng | Container chưa đọc lại | `docker compose up -d --force-recreate litellm` |
