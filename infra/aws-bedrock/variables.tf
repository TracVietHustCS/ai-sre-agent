variable "aws_profile" {
  description = "AWS CLI profile dùng để chạy Terraform (IAM user admin của tài khoản đồ án)"
  type        = string
  default     = "ai-sre"
}

variable "account_id" {
  description = "ID tài khoản AWS của đồ án. Provider từ chối chạy nếu profile trỏ sang tài khoản khác"
  type        = string
}

variable "region" {
  description = "Region gọi Bedrock"
  type        = string
  default     = "us-east-1"
}

variable "members" {
  description = "Thành viên nhóm, mỗi người một IAM user tên ai-sre-<member>"
  type        = set(string)
}

variable "foundation_models" {
  description = "Model gọi trực tiếp theo region (on-demand)"
  type        = list(string)
  default = [
    "amazon.nova-micro-v1:0",       # cheap
    "amazon.nova-lite-v1:0",        # cheap-backup
    "openai.gpt-oss-120b-1:0",      # strong
    "amazon.titan-embed-text-v2:0", # embed
  ]
}

variable "global_profile_models" {
  description = "Model gọi qua inference profile global. (tên model không có tiền tố global.)"
  type        = list(string)
  default = [
    "amazon.nova-2-lite-v1:0", # strong-backup
  ]
}

variable "budget_limit_usd" {
  description = "Ngân sách hằng tháng cho cả tài khoản (USD). Budgets chỉ cảnh báo, không chặn"
  type        = number
  default     = 15
}

variable "budget_alert_emails" {
  description = "Email nhận cảnh báo ngân sách"
  type        = list(string)
}
