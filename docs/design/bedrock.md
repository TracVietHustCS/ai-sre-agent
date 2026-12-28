# Thiết kế: Amazon Bedrock

> Trạng thái: đang triển khai (cập nhật 2026-12-13). Bước 1–4 xong: Terraform đã apply, cả 4 model gọi được trực tiếp và qua LiteLLM, smoke test 23 PASS / 1 WARN / 0 FAIL. Bước 5: đã có hướng dẫn và phát key; còn đo token thật khi backend gọi được LLM. Giá tra lại ngày 2026-12-13 từ AWS Price List API.

**Phạm vi.** Phần Bedrock phía sau LiteLLM (service LiteLLM do leader dựng): model, quyền truy cập, chi phí và tài liệu cho nhóm. Các phần khác chỉ gọi `http://litellm:4000/v1` với tên model `cheap` hoặc `strong`, không cần biết phía sau là Bedrock.

![Kiến trúc Amazon Bedrock](bedrock-architecture.png)

Bản chỉnh sửa được: [`bedrock-architecture.drawio`](bedrock-architecture.drawio). Sửa xong thì xuất lại PNG.

## 1. Quyết định thiết kế

| Hạng mục | Quyết định | Lý do |
|---|---|---|
| `cheap` | `amazon.nova-micro-v1:0` | $0,035 / $0,14 mỗi 1M token vào/ra; có tool calling |
| `strong` | `openai.gpt-oss-120b-1:0` | $0,15 / $0,60 mỗi 1M token vào/ra; open-weight của OpenAI, có tool calling và reasoning. Rẻ nhất trong nhóm model mạnh gọi được (xem "Thay đổi so với thiết kế ban đầu") |
| Model dự phòng | `amazon.nova-lite-v1:0` cho `cheap`, `global.amazon.nova-2-lite-v1:0` cho `strong` | $0,06 / $0,24 và $0,30 / $2,50. Nova 2 Lite khác nhà cung cấp với gpt-oss nên ít khi lỗi cùng lúc; cũng là ứng viên thay `strong` nếu gpt-oss yếu |
| `embed` | `amazon.titan-embed-text-v2:0` | $0,02 mỗi 1M token vào; đổi text thành vector 1024 chiều cho RAG, đọc tối đa 8k token mỗi đoạn |
| Region | `us-east-1` | Cả bốn model đều gọi được từ đây. Nova 2 Lite dùng profile `global.` (rẻ hơn khoảng 10% so với gọi trong region) |
| API | Converse, qua `bedrock/converse/...` | LiteLLM hỗ trợ tool calling qua API này |
| Tài khoản | Tài khoản AWS sẵn có của một thành viên, không thuộc Organization nào, gần như chỉ dùng cho đồ án | Tài khoản mới tạo bị AWS khóa Bedrock nhiều ngày; tài khoản cũ gọi được ngay và không có SCP chặn |
| Credential | Mỗi thành viên 1 IAM user + access key, policy chỉ gọi 5 model đã chọn | Khớp khung `.env` có sẵn của LiteLLM, không phải làm mới credential định kỳ |
| Hạ tầng | Terraform cho IAM và Budget (`infra/aws-bedrock/`) | Tái tạo được, review được qua PR, `terraform destroy` là sạch |
| Không dùng | Bedrock Agents, Knowledge Bases | Trùng với LangGraph và Qdrant |

Giá lấy từ bảng giá công khai của AWS cho `us-east-1`.

### Thay đổi so với thiết kế ban đầu (2026-12-13)

Thiết kế ban đầu chọn `strong` = Claude Haiku 5.5 ($0,10 / $0,50). Khi triển khai:

- Tài khoản AWS mới tạo bị khóa gọi model (`Operation not allowed`) hơn 2 ngày, nên chuyển sang tài khoản sẵn có của một thành viên.
- Ở tài khoản đó, Haiku 5.5 báo `not available for this account` (phải liên hệ AWS). Các model khác gọi được ngay, kể cả Claude Haiku 4.5.
- So sánh các ứng viên `strong` (giá tra từ AWS Price List API, mỗi ca giả định 80k vào + 5k ra):

| Model | Vào / ra mỗi 1M token | Mỗi ca | Eval 360 lượt | Kết quả |
|---|---|---|---|---|
| gpt-oss-120b | $0,15 / $0,60 | ~$0,015 | ~$5,4 | **Chọn làm `strong`** |
| Nova 2 Lite (`global.`) | $0,30 / $2,50 | ~$0,037 | ~$13 | **Chọn làm `strong-backup`** |
| Nova Pro | $0,80 / $3,20 | ~$0,08 | ~$29 | Loại: đắt |
| Claude Haiku 4.5 | $1,00 / ~$5,00 | ~$0,105 | ~$38 | Loại: đắt gấp khoảng 10 lần |
| Claude Haiku 5.5 | $0,10 / $0,50 | ~$0,0105 | ~$3,8 | Không dùng được ở tài khoản này; có thể quay lại nếu AWS mở |

Leader đã chốt bộ model này.

### Ước tính chi phí

Tổng cho cả dự án, tính chung cả nhóm: **khoảng $13 nếu tối ưu eval, khoảng $20 nếu không**. Gần như toàn bộ là tiền gọi model trên Bedrock.

| Khoản | Chưa tối ưu eval | Đã tối ưu eval |
|---|---|---|
| Eval lấy số cho báo cáo (mức tối đa) | ~$12,2 (810 lượt) | ~$5,4 (360 lượt) |
| Chạy thử khi phát triển (giả sử 500 ca bằng `strong`) | ~$7,5 | ~$7,5 |
| LiteLLM, backend, PostgreSQL, Qdrant, kind, model ML (chạy trên laptop) | $0 | $0 |
| IAM, AWS Budgets (chỉ cảnh báo) | $0 | $0 |
| Gemini làm judge (đề xuất, nhóm chưa chốt) | $0 nếu trong free tier | $0 nếu trong free tier |

Chi phí mỗi ca, giả định 80k token vào và 5k token ra, chưa caching:

| Model | Mỗi ca | 30 ca × 3 lần |
|---|---|---|
| `cheap` (Nova Micro) | ~$0,0035 | ~$0,3 |
| `strong` (gpt-oss-120b) | ~$0,015 | ~$1,4 |

- Khoản eval tính như thể mọi lượt đều dùng `strong`, nên thực tế sẽ thấp hơn.
- Số token là giả định, đo lại ở bước 5. Nếu agent dùng gấp đôi token, chi phí cũng gấp đôi.
- Chưa gồm: thuế, máy chủ cloud nếu nhóm thuê, API key của nhà cung cấp khác.
- gpt-oss là model reasoning: phần "suy nghĩ" tính vào token ra, nên số token ra thực tế có thể cao hơn giả định. Đo lại ở bước 5.
- Nếu không tối ưu eval thì tổng có thể vượt Budget $15: nên áp dụng mục "Tối ưu eval".
- Sonnet 5.5 bị loại vì một cấu hình (30 ca × 3 lần) đã tốn khoảng $19.

### Tối ưu eval

Đề xuất cho người làm eval harness, cần nhóm thống nhất trước khi viết script. "Cấu hình" là một phiên bản của agent, không phải một model; mọi cấu hình dùng chung `cheap` và `strong`.

| Cách làm | Số lượt chạy | Chi phí tối đa |
|---|---|---|
| Theo README: 9 cấu hình × 30 ca × 3 lần | 810 | ~$12,2 |
| Gộp 4 ngưỡng router, còn 6 cấu hình | 540 | ~$8,1 |
| Thêm: 3 cấu hình chính chạy 3 lần, 3 cấu hình còn lại chạy 1 lần | **360** | **~$5,4** |

1. **Gộp ngưỡng router.** Ngưỡng chỉ quyết định ca nào đi nhánh `cheap`, ca nào đi nhánh `strong`. Chạy mỗi ca qua cả hai nhánh, lưu kết quả, rồi tính mọi ngưỡng từ dữ liệu đó mà không gọi LLM lại. Nhánh `strong` dùng lại kết quả của cấu hình + RAG, với điều kiện các phần còn lại của agent giống hệt. Báo cáo phải ghi rõ cách tính này.
2. **Chỉ lặp 3 lần ở cấu hình chính:** chỉ `cheap`, chỉ `strong` và bản tốt nhất. Không kết luận từ chênh lệch nhỏ ở các cấu hình chạy 1 lần.
3. **Chạy 5 ca trước,** ổn mới chạy đủ 30 ca.
4. **Lưu toàn bộ kết quả từng ca và cho phép chạy tiếp từ ca bị dừng,** để sửa cách chấm hoặc gặp lỗi thì không phải chạy lại agent.
5. **Giảm token mỗi ca:** bật prompt caching, giới hạn số lần gọi tool, cắt ngắn log và output `kubectl`.

Thời gian chạy giảm từ khoảng 13–27 giờ xuống 6–12 giờ.

### Điều kiện để giữ cặp model này

Chạy thử 10 ca bằng cả hai model trước khi thu dữ liệu router:

- Nova Micro gọi tool sai định dạng thường xuyên: đổi `cheap` sang Nova Lite. Dấu hiệu sớm: khi test "Reply with exactly one word: pong", Micro 3 lần trả lời sai ("table", "ping", "Tennis"), các model khác đều đúng.
- Hai model đúng ngang nhau: router không có tác dụng, báo cáo đúng kết quả đó và dùng model rẻ hơn.
- gpt-oss-120b sai quá nhiều ở ca khó: đổi `strong` sang Nova 2 Lite (chi phí khoảng gấp 2,5 lần, cần nâng Budget lên khoảng $25–30).

## 2. Các bước triển khai

Tổng ước tính: khoảng 5 ngày công.

### Bước 1: Thông đường (0,5–1 ngày)

- [x] Tạo tài khoản AWS riêng cho đồ án (gói trả phí, không có credit), bật MFA cho root, tạo IAM user admin. Không dùng root cho CLI.
- [x] Tạo AWS profile riêng cho dự án, chạy `aws sts get-caller-identity` để chắc chắn đúng tài khoản.
- [x] Chạy `aws bedrock list-foundation-models --region us-east-1` và `aws bedrock list-inference-profiles --region us-east-1`: cả 4 model ở mục 1 đều `ACTIVE`.
- [x] Gọi thử từng model bằng `aws bedrock-runtime converse`. Tài khoản mới tạo bị khóa nhiều ngày, nên chuyển sang tài khoản sẵn có của một thành viên; ở đó cả 4 model gọi được ngay.

**Xong khi:** `cheap` và `strong` đều trả lời được qua AWS CLI.

### Bước 2: IAM và ngân sách (1 ngày)

Toàn bộ viết bằng Terraform ở [`infra/aws-bedrock/`](../../infra/aws-bedrock/README.md). Chỉ người giữ tài khoản AWS chạy `terraform apply`.

- [x] Policy `ai-sre-bedrock-invoke`: chỉ `bedrock:InvokeModel` và `bedrock:InvokeModelWithResponseStream` (Converse và ConverseStream dùng hai quyền này). Nova Micro, Nova Lite và gpt-oss chỉ cần ARN foundation model. Nova 2 Lite qua profile `global.` cần đủ 3 ARN: inference profile, foundation model ở mọi region, và foundation model không có region (`arn:aws:bedrock:::foundation-model/...`).
- [x] Group `ai-sre-bedrock-users` gắn policy trên. Mỗi thành viên 1 IAM user `ai-sre-<tên>` trong group, chỉ có access key, không có mật khẩu console.
- [x] AWS Budgets $15/tháng cho cả tài khoản, gửi về 1 email ở 50%, 80%, 100% và khi dự báo vượt 100%.
- [x] `allowed_account_ids` trong provider để không apply nhầm sang tài khoản khác.
- [x] `terraform apply` (2026-12-11; chuyển sang tài khoản mới và apply lại 2026-12-13). Policy đã kiểm tra bằng key thật: 4 model qua được IAM, model khác và `ListFoundationModels` bị `AccessDenied`.
- [x] Gửi key **riêng** cho từng người sau khi gọi thử model thành công (2026-12-13: đã thử cả 5 key gọi được model, gửi riêng từng người).

**Xong khi:** key của một thành viên gọi được 4 model đã chọn và bị từ chối với model khác.

### Bước 3: LiteLLM (1 ngày)

> Giải thích đầy đủ cách nối, đọc config và đổi model: [`litellm-bedrock.md`](litellm-bedrock.md).

Leader dựng service LiteLLM trong Docker Compose (`infra/docker-compose.yml`), chạy local trên máy từng người. Phần này chỉ sửa `infra/litellm/config.yaml` và `infra/.env.example`.

- [x] Sửa `infra/litellm/config.yaml`, giữ các thiết lập sẵn có của leader (`master_key`, `drop_params`, `num_retries`):

```yaml
model_list:
  - model_name: cheap
    litellm_params:
      model: bedrock/converse/amazon.nova-micro-v1:0
      aws_region_name: us-east-1
      aws_access_key_id: os.environ/AWS_ACCESS_KEY_ID
      aws_secret_access_key: os.environ/AWS_SECRET_ACCESS_KEY
      input_cost_per_token: 0.000000035     # $0,035 / 1M
      output_cost_per_token: 0.00000014     # $0,14 / 1M
  - model_name: strong
    litellm_params:
      model: bedrock/converse/openai.gpt-oss-120b-1:0
      aws_region_name: us-east-1
      aws_access_key_id: os.environ/AWS_ACCESS_KEY_ID
      aws_secret_access_key: os.environ/AWS_SECRET_ACCESS_KEY
      input_cost_per_token: 0.00000015      # $0,15 / 1M
      output_cost_per_token: 0.0000006      # $0,60 / 1M
  - model_name: cheap-backup
    litellm_params:
      model: bedrock/converse/amazon.nova-lite-v1:0
      aws_region_name: us-east-1
      aws_access_key_id: os.environ/AWS_ACCESS_KEY_ID
      aws_secret_access_key: os.environ/AWS_SECRET_ACCESS_KEY
      input_cost_per_token: 0.00000006
      output_cost_per_token: 0.00000024
  - model_name: strong-backup
    litellm_params:
      model: bedrock/converse/global.amazon.nova-2-lite-v1:0
      aws_region_name: us-east-1
      aws_access_key_id: os.environ/AWS_ACCESS_KEY_ID
      aws_secret_access_key: os.environ/AWS_SECRET_ACCESS_KEY
      input_cost_per_token: 0.0000003
      output_cost_per_token: 0.0000025

router_settings:
  num_retries: 2
  fallbacks:
    - cheap: [cheap-backup]     # thay cho cheap → strong hiện tại
    - strong: [strong-backup]

general_settings:
  master_key: os.environ/LITELLM_MASTER_KEY

litellm_settings:
  drop_params: true
  max_budget: 2.5               # USD trên máy này; vượt là chặn
  budget_duration: 30d
```

- [x] Khai báo giá thủ công như trên, vì LiteLLM có thể chưa biết giá model mới; thiếu giá thì chi phí ghi là 0 và `max_budget` mất tác dụng.
- [x] Bỏ comment `AWS_ACCESS_KEY_ID` / `AWS_SECRET_ACCESS_KEY` trong `infra/.env.example`. Key thật chỉ nằm trong `infra/.env` (đã gitignore) trên máy từng người.
- [x] Tạo `infra/litellm/config.eval.yaml` giống hệt nhưng **không có `fallbacks`**, để số liệu eval không lẫn nhiều model. Fallback trong `config.yaml` chỉ chuyển sang model dự phòng **cùng hạng** (`cheap → cheap-backup`, `strong → strong-backup`), không chuyển `cheap → strong`.

**Xong khi:** gọi `cheap` và `strong` qua LiteLLM thành công, chi phí được ghi khác 0.

### Bước 4: Kiểm thử tương thích (1 ngày)

- [x] Viết `scripts/smoke_bedrock.py`, gọi qua đúng `ChatOpenAI` (LangChain) mà backend dùng, `temperature=0`.
- [x] Thử chat, một tool call, nhiều lượt tool, `tool_choice` ép buộc, streaming và JSON cho Critic trên cả 4 model.
- [x] Đo riêng độ ổn định JSON của Critic (10 lần mỗi cách).

**Kết quả (2026-12-13): 23 PASS, 1 WARN, 0 FAIL.** Tổng chi phí cho mọi lần test: khoảng $0,0085.

| Bài | `cheap` Nova Micro | `strong` gpt-oss-120b | `cheap-backup` Nova Lite | `strong-backup` Nova 2 Lite |
|---|---|---|---|---|
| Chat | PASS | PASS | PASS | PASS |
| Tool call đúng tên + tham số | PASS | PASS | PASS | PASS |
| Nhiều lượt (sau OOMKilled gọi tiếp `get_pod_logs`) | PASS, tự dùng `previous=true` | PASS, tự dùng `previous=true` | PASS | PASS, tự dùng `previous=true` |
| `tool_choice` ép một tool | PASS | **WARN**: bỏ qua, gọi tool khác | PASS | PASS (gọi thêm tool thứ hai) |
| Streaming | PASS | PASS | PASS | PASS |
| JSON Critic | PASS | PASS | PASS | PASS |

Độ ổn định JSON Critic, 10 lần, 5 tình huống × 2 (đúng dạng / kết luận đúng):

| Model | `function_calling` | `json_schema` |
|---|---|---|
| `strong` (gpt-oss) | 10/10 / 8/10 | **10/10 / 10/10** |
| `cheap` (Nova Micro) | 10/10 / 4/10 | 10/10 / 8/10 |

**Kết luận cho người làm backend:**

1. **Critic dùng `strong` và `with_structured_output(..., method="json_schema")`.** Nova Micro đánh giá sai quá nhiều để làm Critic.
2. **Không dựa vào `tool_choice` ép một tool cụ thể với `strong`.** gpt-oss-120b trên Bedrock bỏ qua (đã kiểm tra cả khi gọi thẳng Bedrock, không qua LiteLLM; Bedrock không báo lỗi). Nếu cần chắc chắn gọi một tool, chỉ đưa đúng tool đó vào `bind_tools`.
3. **gpt-oss là model reasoning:** đặt `max_tokens` đủ lớn (script dùng 1024); quá nhỏ thì hết token cho phần "suy nghĩ" và không ra chữ.
4. **Giữ `cheap` = Nova Micro:** đạt mọi bài agent cần (tool calling, nhiều lượt, streaming). Lỗi trả lời "pong" thành "game"/"Tennis" chỉ là hiểu nhầm câu mơ hồ, không lặp lại với câu hỏi rõ ràng.
5. Trả lời tự do của `strong` rất dài (bảng, checklist): khi viết prompt cho agent nên yêu cầu ngắn gọn để giảm token ra.

Chạy lại: xem đầu file `scripts/smoke_bedrock.py`.

### Bước 5: Chi phí và bàn giao (1 ngày)

- [ ] Đo token thật trên 3 ca lỗi, cập nhật ước tính chi phí. **Chờ backend:** `agent-backend` chưa có code gọi LLM (2026-12-13).
- [ ] Bật prompt caching cho system prompt và tool, đo lại. Làm cùng lúc với việc đo token.
- [x] Viết hướng dẫn cho thành viên: nhận key, điền `.env`, chạy LiteLLM, thử một câu, dùng trong LangChain, lỗi thường gặp ([`infra/README.md`](../../infra/README.md), mục "Bắt đầu").
- [x] Chuẩn bị key riêng cho 5 thành viên (2026-12-13), đã thử từng key gọi được model; gửi riêng từng người.

**Xong khi:** một thành viên khác tự cài và chạy được smoke test chỉ bằng tài liệu.

## 3. Rủi ro

| Rủi ro | Hậu quả | Cách xử lý |
|---|---|---|
| Tài khoản AWS mới tạo bị khóa Bedrock lâu | Chưa gọi được model nào | Đã gặp: chuyển sang tài khoản sẵn có của thành viên. Terraform chỉ cần đổi `account_id` + `aws_profile` |
| Model mới (ví dụ Haiku 5.5) chưa mở cho tài khoản | Không dùng được model định chọn | Đã gặp: dùng gpt-oss-120b; gọi thử mọi model ở bước 1 trước khi chốt |
| gpt-oss là model reasoning | Token ra nhiều hơn giả định, chi phí cao hơn; `max_tokens` quá nhỏ thì không ra chữ | Đặt `max_tokens` đủ lớn; đo token thật ở bước 5 |
| Nova Micro quá yếu cho vòng lặp ReAct | Gọi sai tool, lặp nhiều lượt, kết quả thấp | Chạy thử 10 ca; đổi sang Nova Lite |
| Nova Micro và Lite ra mắt từ 12/2024, đã qua mốc EOL sớm nhất (12/2025) | AWS có thể chuyển sang Legacy, tài khoản mới không dùng được | Kiểm tra trạng thái ở bước 1; AWS báo trước ít nhất 6 tháng |
| `cheap` và `strong` chênh giá chỉ khoảng 4 lần | Router tiết kiệm được ít tiền tuyệt đối | Báo cáo theo tỉ lệ %, không theo số USD |
| Hạn mức LiteLLM tính theo từng máy | Đặt nhầm $15 mỗi máy thì 6 máy thành $90 | Chia nhỏ: `max_budget: 2.5` mỗi máy; Budget AWS $15 báo tổng |
| AWS Budgets cập nhật trễ và mặc định chỉ cảnh báo | Vượt ngân sách trước khi biết | Lấy hạn mức LiteLLM làm lớp chặn chính |
| LiteLLM chưa biết giá model mới | Chi phí ghi là 0, hạn mức mất tác dụng | Khai báo giá thủ công, đối chiếu với AWS Cost Explorer |
| Lộ access key (commit nhầm `.env`, gửi vào nhóm chat) | Người khác gọi model bằng tiền của nhóm | Policy chỉ gọi 4 model; gửi key riêng từng người; xoay key bằng `terraform apply -replace`; Budget báo khi chi bất thường |
| `terraform.tfstate` chứa secret của mọi key | Lộ file là lộ toàn bộ key | State chỉ nằm trên máy người chạy, đã gitignore; xong đồ án `terraform destroy` |
| Fallback tự kích hoạt khi eval | Số liệu lẫn nhiều model | Tắt fallback trong cấu hình eval |
| Model mới không nhận một số tham số | Critic hoặc tool calling lỗi | Phát hiện ở bước 4, trước khi ghép với backend |

## Nguồn

- [Claude on Amazon Bedrock (bedrock-runtime)](https://platform.claude.com/docs/en/build-with-claude/claude-on-amazon-bedrock-legacy)
- [Claude in Amazon Bedrock: quyền truy cập](https://platform.claude.com/docs/en/build-with-claude/claude-in-amazon-bedrock)
- [Claude pricing](https://platform.claude.com/docs/en/about-claude/pricing)
- [AWS: Model access](https://docs.aws.amazon.com/bedrock/latest/userguide/model-access.html)
- [AWS: Quyền cho inference profile](https://docs.aws.amazon.com/bedrock/latest/userguide/inference-profiles-prereq.html)
- [LiteLLM: Bedrock](https://docs.litellm.ai/docs/providers/bedrock)
- [LiteLLM: Fallback](https://docs.litellm.ai/docs/proxy/reliability)
- [LiteLLM: Budget cho proxy](https://docs.litellm.ai/docs/proxy/users)
- [LiteLLM: Khai báo giá thủ công](https://docs.litellm.ai/docs/proxy/custom_pricing)
- [Bảng giá AWS: Bedrock](https://pricing.us-east-1.amazonaws.com/offers/v1.0/aws/AmazonBedrock/current/us-east-1/index.json) (Nova, gpt-oss)
- [Bảng giá AWS: Bedrock Foundation Models](https://pricing.us-east-1.amazonaws.com/offers/v1.0/aws/AmazonBedrockFoundationModels/current/us-east-1/index.json) (Claude)
- [Model card Nova Micro](https://docs.aws.amazon.com/bedrock/latest/userguide/model-card-amazon-nova-micro.html)
- [Model card gpt-oss-120b](https://docs.aws.amazon.com/bedrock/latest/userguide/model-card-openai-gpt-oss-120b.html)
