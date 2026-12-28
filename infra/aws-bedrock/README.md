# infra/aws-bedrock: quyền gọi Amazon Bedrock

Terraform tạo phần AWS để LiteLLM gọi được Bedrock. Thiết kế chi tiết: [`docs/design/bedrock.md`](../../docs/design/bedrock.md).

```
Tài khoản AWS đồ án (us-east-1)
├── IAM policy  ai-sre-bedrock-invoke     chỉ InvokeModel* trên 5 model
├── IAM group   ai-sre-bedrock-users      gắn policy trên
├── IAM user    ai-sre-<thành viên> × 6   mỗi người 1 access key, không có console
└── Budget      ai-sre-monthly            $15/tháng, mail ở 50/80/100% và khi dự báo vượt
```

| Model | Vai trò trong LiteLLM | Cách gọi |
|---|---|---|
| `amazon.nova-micro-v1:0` | `cheap` | trực tiếp |
| `openai.gpt-oss-120b-1:0` | `strong` | trực tiếp |
| `amazon.nova-lite-v1:0` | `cheap-backup` | trực tiếp |
| `amazon.titan-embed-text-v2:0` | `embed` | trực tiếp |
| `global.amazon.nova-2-lite-v1:0` | `strong-backup` | inference profile `global.` |

Đổi model: sửa `foundation_models` / `global_profile_models` trong `variables.tf` (hoặc ghi đè trong `terraform.tfvars`), rồi `terraform apply`. Nhớ sửa cả `infra/litellm/config*.yaml`.

## Ai chạy

Chỉ **một người giữ tài khoản AWS** chạy Terraform, bằng profile IAM admin (`ai-sre`). Thành viên khác không cần cài Terraform, chỉ nhận access key.

## Chạy lần đầu

```bash
cd infra/aws-bedrock
cp terraform.tfvars.example terraform.tfvars   # điền account_id, members, email
aws login --profile ai-sre                      # đăng nhập IAM user admin, KHÔNG dùng root
terraform init
terraform plan                                  # xem trước, chưa tạo gì
terraform apply
```

`allowed_account_ids` trong provider làm Terraform **từ chối chạy** nếu profile trỏ sang tài khoản khác.

Cảnh báo Budget gửi thẳng tới email trong `budget_alert_emails`, **không cần xác nhận đăng ký** (chỉ kênh SNS mới cần). Mail đến từ `budgets@costalerts.amazonaws.com`, nên kiểm tra cả thư mục Spam.

Tài khoản mới còn được AWS tự bật **Cost Anomaly Detection** (miễn phí, gửi về email root, ngưỡng mặc định $100). Không liên quan đến Terraform này, để nguyên cũng được.

## Phát key cho thành viên

```bash
terraform output access_key_ids                                      # ID, không bí mật
terraform output -json secret_access_keys | jq -r '."an.nguyen"'       # secret của một người
```

Gửi **riêng** cho từng người qua tin nhắn cá nhân, không gửi vào nhóm chat. Người nhận điền vào `infra/.env` trên máy mình:

```
AWS_ACCESS_KEY_ID=AKIA...
AWS_SECRET_ACCESS_KEY=...
```

## Thêm, bớt người, xoay key

- Thêm/bớt: sửa `members` trong `terraform.tfvars`, rồi `terraform apply`.
- Lộ key của một người: `terraform apply -replace='aws_iam_access_key.member["an.nguyen"]'` để tạo key mới, key cũ bị xoá.

## Bảo mật

- `terraform.tfstate` chứa **secret của mọi key dạng plaintext**. File này đã gitignore và chỉ nằm trên máy người chạy. Không gửi, không commit, không để vào thư mục đồng bộ cloud.
- Policy chỉ cho gọi đúng 5 model. Lộ key thì chỉ tốn tiền gọi model, không làm được gì khác với tài khoản.
- Budget **chỉ cảnh báo, không chặn**. Lớp chặn thật là `max_budget` trong LiteLLM trên từng máy (khoảng $2,5/người).
- Model của bên thứ ba (ví dụ Claude, gpt-oss) có thể cần quyền AWS Marketplace ở lần gọi đầu tiên. Nên gọi thử một lần bằng user admin trước khi phát key.

## Dọn dẹp khi xong đồ án

```bash
terraform destroy    # xoá user, key, group, policy, budget
```
