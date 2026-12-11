# Thiết kế: Amazon Bedrock

> Trạng thái: đang triển khai (cập nhật 2026-12-11). Đã có tài khoản AWS riêng cho đồ án và Terraform cho IAM + Budget (`infra/aws-bedrock/`). Đang chờ AWS xác minh tài khoản mới để gọi thử model. Thông tin model và giá tra ngày 2026-12-04.

**Phạm vi.** Phần Bedrock phía sau LiteLLM (service LiteLLM do leader dựng): model, quyền truy cập, chi phí và tài liệu cho nhóm. Các phần khác chỉ gọi `http://litellm:4000/v1` với tên model `cheap` hoặc `strong`, không cần biết phía sau là Bedrock.

![Kiến trúc Amazon Bedrock](bedrock-architecture.png)

Bản chỉnh sửa được: [`bedrock-architecture.drawio`](bedrock-architecture.drawio). Sửa xong thì xuất lại PNG.

## 1. Quyết định thiết kế

| Hạng mục | Quyết định | Lý do |
|---|---|---|
| `cheap` | `amazon.nova-micro-v1:0` | $0,035 / $0,14 mỗi 1M token vào/ra; có tool calling |
| `strong` | `global.anthropic.claude-haiku-5-5` | $0,10 / $0,50 mỗi 1M token vào/ra (prompt tối đa 100k token); có tool calling, structured output và caching cho tool |
| Model dự phòng | `amazon.nova-lite-v1:0` cho `cheap`, `openai.gpt-oss-120b-1:0` cho `strong` | $0,06 / $0,24 và $0,15 / $0,60 |
| Region | `us-east-1` | Cả bốn model đều gọi được từ đây. Riêng Haiku 5.5 dùng profile `global.`, rẻ hơn 10% so với `us.` |
| API | Converse, qua `bedrock/converse/...` | LiteLLM hỗ trợ tool calling qua API này |
| Tài khoản | Một tài khoản AWS độc lập chỉ dùng cho đồ án | Tách chi phí và quyền khỏi mọi thứ khác; xong đồ án thì đóng |
| Credential | Mỗi thành viên 1 IAM user + access key, policy chỉ gọi 4 model | Khớp khung `.env` có sẵn của LiteLLM, không phải làm mới credential định kỳ |
| Hạ tầng | Terraform cho IAM và Budget (`infra/aws-bedrock/`) | Tái tạo được, review được qua PR, `terraform destroy` là sạch |
| Không dùng | Bedrock Agents, Knowledge Bases, Titan Embeddings | Trùng với LangGraph, Qdrant và MiniLM |

Giá lấy từ bảng giá công khai của AWS cho `us-east-1`.

### Ước tính chi phí

Tổng cho cả dự án, tính chung cả nhóm: **khoảng $9 nếu tối ưu eval, $10–15 nếu không**. Gần như toàn bộ là tiền gọi model trên Bedrock.

| Khoản | Chưa tối ưu eval | Đã tối ưu eval |
|---|---|---|
| Eval lấy số cho báo cáo (mức tối đa) | ~$8,5 (810 lượt) | ~$3,8 (360 lượt) |
| Chạy thử khi phát triển (giả sử 500 ca bằng `strong`) | ~$5 | ~$5 |
| LiteLLM, backend, PostgreSQL, Qdrant, kind, model ML (chạy trên laptop) | $0 | $0 |
| IAM, AWS Budgets (chỉ cảnh báo) | $0 | $0 |
| Gemini làm judge (đề xuất, nhóm chưa chốt) | $0 nếu trong free tier | $0 nếu trong free tier |

Chi phí mỗi ca, giả định 80k token vào và 5k token ra, chưa caching:

| Model | Mỗi ca | 30 ca × 3 lần |
|---|---|---|
| `cheap` (Nova Micro) | ~$0,0035 | ~$0,3 |
| `strong` (Haiku 5.5) | ~$0,0105 | ~$1 |

- Khoản eval tính như thể mọi lượt đều dùng `strong`, nên thực tế sẽ thấp hơn.
- Số token là giả định, đo lại ở bước 5. Nếu agent dùng gấp đôi token, chi phí cũng gấp đôi.
- Chưa gồm: thuế, máy chủ cloud nếu nhóm thuê, API key của nhà cung cấp khác.
- Sonnet 5.5 bị loại vì một cấu hình (30 ca × 3 lần) đã tốn khoảng $19.

### Tối ưu eval

Đề xuất cho người làm eval harness, cần nhóm thống nhất trước khi viết script. "Cấu hình" là một phiên bản của agent, không phải một model; mọi cấu hình dùng chung `cheap` và `strong`.

| Cách làm | Số lượt chạy | Chi phí tối đa |
|---|---|---|
| Theo README: 9 cấu hình × 30 ca × 3 lần | 810 | ~$8,5 |
| Gộp 4 ngưỡng router, còn 6 cấu hình | 540 | ~$5,7 |
| Thêm: 3 cấu hình chính chạy 3 lần, 3 cấu hình còn lại chạy 1 lần | **360** | **~$3,8** |

1. **Gộp ngưỡng router.** Ngưỡng chỉ quyết định ca nào đi nhánh `cheap`, ca nào đi nhánh `strong`. Chạy mỗi ca qua cả hai nhánh, lưu kết quả, rồi tính mọi ngưỡng từ dữ liệu đó mà không gọi LLM lại. Nhánh `strong` dùng lại kết quả của cấu hình + RAG, với điều kiện các phần còn lại của agent giống hệt. Báo cáo phải ghi rõ cách tính này.
2. **Chỉ lặp 3 lần ở cấu hình chính:** chỉ `cheap`, chỉ `strong` và bản tốt nhất. Không kết luận từ chênh lệch nhỏ ở các cấu hình chạy 1 lần.
3. **Chạy 5 ca trước,** ổn mới chạy đủ 30 ca.
4. **Lưu toàn bộ kết quả từng ca và cho phép chạy tiếp từ ca bị dừng,** để sửa cách chấm hoặc gặp lỗi thì không phải chạy lại agent.
5. **Giảm token mỗi ca:** bật prompt caching, giới hạn số lần gọi tool, cắt ngắn log và output `kubectl`.

Thời gian chạy giảm từ khoảng 13–27 giờ xuống 6–12 giờ.

### Điều kiện để giữ cặp model này

Chạy thử 10 ca bằng cả hai model trước khi thu dữ liệu router:

- Nova Micro gọi tool sai định dạng thường xuyên: đổi `cheap` sang Nova Lite.
- Hai model đúng ngang nhau: router không có tác dụng, báo cáo đúng kết quả đó và dùng model rẻ hơn.
- Haiku 5.5 sai quá nhiều ở ca khó: thử model mạnh hơn trên riêng các ca đó.

## 2. Các bước triển khai

Tổng ước tính: khoảng 5 ngày công.

### Bước 1: Thông đường (0,5–1 ngày)

- [x] Tạo tài khoản AWS riêng cho đồ án (gói trả phí, không có credit), bật MFA cho root, tạo IAM user admin. Không dùng root cho CLI.
- [x] Tạo AWS profile riêng cho dự án, chạy `aws sts get-caller-identity` để chắc chắn đúng tài khoản.
- [x] Chạy `aws bedrock list-foundation-models --region us-east-1` và `aws bedrock list-inference-profiles --region us-east-1`: cả 4 model ở mục 1 đều `ACTIVE`.
- [ ] Gọi thử từng model bằng `aws bedrock-runtime converse`. Tài khoản mới phải chờ AWS xác minh (thường vài giờ) mới gọi được. Lần gọi Claude đầu tiên có thể cần quyền AWS Marketplace, nên gọi bằng user admin.

**Xong khi:** `cheap` và `strong` đều trả lời được qua AWS CLI.

### Bước 2: IAM và ngân sách (1 ngày)

Toàn bộ viết bằng Terraform ở [`infra/aws-bedrock/`](../../infra/aws-bedrock/README.md). Chỉ người giữ tài khoản AWS chạy `terraform apply`.

- [x] Policy `ai-sre-bedrock-invoke`: chỉ `bedrock:InvokeModel` và `bedrock:InvokeModelWithResponseStream` (Converse và ConverseStream dùng hai quyền này). Nova và gpt-oss chỉ cần ARN foundation model. Haiku 5.5 qua profile `global.` cần đủ 3 ARN: inference profile, foundation model ở mọi region, và foundation model không có region (`arn:aws:bedrock:::foundation-model/...`).
- [x] Group `ai-sre-bedrock-users` gắn policy trên. Mỗi thành viên 1 IAM user `ai-sre-<tên>` trong group, chỉ có access key, không có mật khẩu console.
- [x] AWS Budgets $15/tháng cho cả tài khoản, gửi về 1 email ở 50%, 80%, 100% và khi dự báo vượt 100%.
- [x] `allowed_account_ids` trong provider để không apply nhầm sang tài khoản khác.
- [x] `terraform apply` (2026-12-11). Policy đã kiểm tra bằng key thật: 4 model qua được IAM, model khác và `ListFoundationModels` bị `AccessDenied`.
- [ ] Gửi key **riêng** cho từng người sau khi gọi thử model thành công.

**Xong khi:** key của một thành viên gọi được 4 model đã chọn và bị từ chối với model khác.

### Bước 3: LiteLLM (1 ngày)

Leader dựng service LiteLLM trong Docker Compose (`infra/docker-compose.yml`), chạy local trên máy từng người. Phần này chỉ sửa `infra/litellm/config.yaml` và `infra/.env.example`.

- [ ] Sửa `infra/litellm/config.yaml`, giữ các thiết lập sẵn có của leader (`master_key`, `drop_params`, `num_retries`):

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
      model: bedrock/converse/global.anthropic.claude-haiku-5-5
      aws_region_name: us-east-1
      aws_access_key_id: os.environ/AWS_ACCESS_KEY_ID
      aws_secret_access_key: os.environ/AWS_SECRET_ACCESS_KEY
      input_cost_per_token: 0.0000001       # $0,10 / 1M
      output_cost_per_token: 0.0000005      # $0,50 / 1M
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
      model: bedrock/converse/openai.gpt-oss-120b-1:0
      aws_region_name: us-east-1
      aws_access_key_id: os.environ/AWS_ACCESS_KEY_ID
      aws_secret_access_key: os.environ/AWS_SECRET_ACCESS_KEY
      input_cost_per_token: 0.00000015
      output_cost_per_token: 0.0000006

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

- [ ] Khai báo giá thủ công như trên, vì LiteLLM có thể chưa biết giá model mới; thiếu giá thì chi phí ghi là 0 và `max_budget` mất tác dụng.
- [ ] Bỏ comment `AWS_ACCESS_KEY_ID` / `AWS_SECRET_ACCESS_KEY` trong `infra/.env.example`. Key thật chỉ nằm trong `infra/.env` (đã gitignore) trên máy từng người.
- [ ] Tạo `infra/litellm/config.eval.yaml` giống hệt nhưng **không có `fallbacks`**, để số liệu eval không lẫn nhiều model. Fallback `cheap → strong` hiện tại còn tệ hơn: ca của `cheap` bị lỗi sẽ âm thầm chạy bằng `strong`.

**Xong khi:** gọi `cheap` và `strong` qua LiteLLM thành công, chi phí được ghi khác 0.

### Bước 4: Kiểm thử tương thích (1 ngày)

- [ ] Viết `scripts/smoke_bedrock.py`, gọi qua đúng `ChatOpenAI` mà backend dùng.
- [ ] Thử chat, một tool call, nhiều lượt tool, streaming và JSON cho Critic.
- [ ] Thử JSON của Critic trên model `strong`. Nova không hỗ trợ structured output của Bedrock, nên đừng dùng tính năng này với `cheap`.
- [ ] Thử riêng `tool_choice` ép buộc và `temperature`, vì model mới có thể không nhận. LangChain có thể ép tool khi dùng structured output.

**Xong khi:** mọi bài thử đạt trên cả `cheap` và `strong`.

### Bước 5: Chi phí và bàn giao (1 ngày)

- [ ] Đo token thật trên 3 ca lỗi, cập nhật ước tính chi phí.
- [ ] Bật prompt caching cho system prompt và tool, đo lại.
- [ ] Viết hướng dẫn cho thành viên: nhận key, điền `.env`, chạy smoke test, lỗi thường gặp, bảng giá.

**Xong khi:** một thành viên khác tự cài và chạy được smoke test chỉ bằng tài liệu.

## 3. Rủi ro

| Rủi ro | Hậu quả | Cách xử lý |
|---|---|---|
| Tài khoản mới chưa được AWS xác minh | Chưa gọi được model nào | Chờ (thường vài giờ); quá 24 giờ thì kiểm tra email, Billing, mở case AWS Support |
| Tài khoản chưa có quyền dùng Haiku 5.5 | Không có `strong` | Gọi thử bằng user admin ở bước 1; tạm dùng gpt-oss-120b |
| Nova Micro quá yếu cho vòng lặp ReAct | Gọi sai tool, lặp nhiều lượt, kết quả thấp | Chạy thử 10 ca; đổi sang Nova Lite |
| Nova Micro và Lite ra mắt từ 12/2024, đã qua mốc EOL sớm nhất (12/2025) | AWS có thể chuyển sang Legacy, tài khoản mới không dùng được | Kiểm tra trạng thái ở bước 1; AWS báo trước ít nhất 6 tháng |
| `cheap` và `strong` chênh giá chỉ khoảng 3 lần | Router tiết kiệm được ít tiền tuyệt đối | Báo cáo theo tỉ lệ %, không theo số USD |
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
- [Model card Claude Haiku 5.5](https://docs.aws.amazon.com/bedrock/latest/userguide/model-card-anthropic-claude-haiku-5-5.html)
- [Model card gpt-oss-120b](https://docs.aws.amazon.com/bedrock/latest/userguide/model-card-openai-gpt-oss-120b.html)
