resource "aws_dynamodb_table" "case_state" {
  name                        = "${local.name}-case-state"
  billing_mode                = "PAY_PER_REQUEST"
  hash_key                    = "case_id"
  deletion_protection_enabled = true
  attribute {
    name = "case_id"
    type = "S"
  }
}

resource "aws_iam_role_policy" "case_state" {
  for_each = var.engine == "anthropic" ? toset(concat(["runtime"], local.chat_mailbox ? ["chat-runtime"] : [])) : toset([])
  name     = "durable-case-state"
  role     = each.key == "runtime" ? aws_iam_role.runtime.name : aws_iam_role.chat_sender[0].name
  policy = jsonencode({ Version = "2012-10-17", Statement = [
    { Effect = "Allow", Action = ["dynamodb:GetItem", "dynamodb:UpdateItem"], Resource = [aws_dynamodb_table.case_state.arn] }
  ] })
}
