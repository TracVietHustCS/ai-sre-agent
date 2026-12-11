locals {
  acct = var.account_id # provider đã ép đúng tài khoản này

  # Model gọi trực tiếp: chỉ cần ARN foundation model trong region
  foundation_model_arns = [
    for m in var.foundation_models : "arn:aws:bedrock:${var.region}::foundation-model/${m}"
  ]

  # Profile global. cần đủ 3 loại ARN:
  #   1. inference profile trong tài khoản
  #   2. foundation model ở mọi region (global có thể định tuyến sang region bất kỳ)
  #   3. foundation model không có region
  global_profile_arns = flatten([
    for m in var.global_profile_models : [
      "arn:aws:bedrock:${var.region}:${local.acct}:inference-profile/global.${m}",
      "arn:aws:bedrock:*::foundation-model/${m}",
      "arn:aws:bedrock:::foundation-model/${m}",
    ]
  ])
}

data "aws_iam_policy_document" "bedrock_invoke" {
  statement {
    sid = "InvokeAllowedModelsOnly"
    actions = [
      "bedrock:InvokeModel",                   # Converse
      "bedrock:InvokeModelWithResponseStream", # ConverseStream
    ]
    resources = concat(local.foundation_model_arns, local.global_profile_arns)
  }
}

resource "aws_iam_policy" "bedrock_invoke" {
  name        = "ai-sre-bedrock-invoke"
  description = "Chỉ cho gọi các model Bedrock đã chọn cho đồ án ai-sre"
  policy      = data.aws_iam_policy_document.bedrock_invoke.json
}

resource "aws_iam_group" "bedrock_users" {
  name = "ai-sre-bedrock-users"
}

resource "aws_iam_group_policy_attachment" "bedrock_invoke" {
  group      = aws_iam_group.bedrock_users.name
  policy_arn = aws_iam_policy.bedrock_invoke.arn
}

# Mỗi thành viên một IAM user: chỉ có access key, không có mật khẩu console
resource "aws_iam_user" "member" {
  for_each = var.members

  name          = "ai-sre-${each.key}"
  force_destroy = true # cho phép terraform destroy xoá user kèm key

  tags = {
    member = each.key
  }
}

resource "aws_iam_user_group_membership" "member" {
  for_each = var.members

  user   = aws_iam_user.member[each.key].name
  groups = [aws_iam_group.bedrock_users.name]
}

# Lưu ý: secret của key nằm dạng plaintext trong terraform.tfstate (đã gitignore)
resource "aws_iam_access_key" "member" {
  for_each = var.members

  user = aws_iam_user.member[each.key].name
}
