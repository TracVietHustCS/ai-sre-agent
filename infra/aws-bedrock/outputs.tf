output "iam_users" {
  description = "IAM user đã tạo cho từng thành viên"
  value       = { for k, u in aws_iam_user.member : k => u.name }
}

output "access_key_ids" {
  description = "Access key ID (không bí mật) của từng thành viên"
  value       = { for k, key in aws_iam_access_key.member : k => key.id }
}

# Xem secret của một người: terraform output -json secret_access_keys | jq -r '."an.nguyen"'
output "secret_access_keys" {
  description = "Secret access key của từng thành viên. BÍ MẬT: chỉ gửi riêng cho đúng người"
  value       = { for k, key in aws_iam_access_key.member : k => key.secret }
  sensitive   = true
}
