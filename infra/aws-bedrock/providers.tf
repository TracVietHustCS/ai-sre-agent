provider "aws" {
  profile = var.aws_profile
  region  = var.region

  # Chốt chặn: chỉ chạy trên đúng tài khoản đồ án, tránh apply nhầm sang tài khoản khác
  allowed_account_ids = [var.account_id]

  default_tags {
    tags = {
      project    = "ai-sre"
      managed-by = "terraform"
    }
  }
}
