locals {
  chat_mailbox          = var.engine == "anthropic" && var.graph_send_secret_arn != ""
  chat_delivery_enabled = local.chat_mailbox && length(var.graph_allowed_recipients) > 0
  chat_mail_environment = local.chat_delivery_enabled ? {
    GRAPH_SEND_AUTH_MODE     = var.graph_send_auth_mode
    GRAPH_SEND_SECRET_ARN    = var.graph_send_secret_arn
    GRAPH_ALLOWED_RECIPIENTS = join(",", sort(tolist(var.graph_allowed_recipients)))
    GRAPH_DELIVERY_TABLE     = aws_dynamodb_table.chat_delivery[0].name
  } : {}
}

resource "aws_dynamodb_table" "chat_delivery" {
  count                       = local.chat_mailbox ? 1 : 0
  name                        = "${local.name}-chat-delivery"
  billing_mode                = "PAY_PER_REQUEST"
  hash_key                    = "delivery_id"
  deletion_protection_enabled = true
  attribute {
    name = "delivery_id"
    type = "S"
  }
}

resource "aws_iam_role" "chat_sender" {
  count                = local.chat_mailbox ? 1 : 0
  name                 = "${local.name}-chat-runtime"
  permissions_boundary = local.boundary
  assume_role_policy = jsonencode({ Version = "2012-10-17", Statement = [{
    Effect = "Allow", Action = "sts:AssumeRole", Principal = { Service = "bedrock-agentcore.amazonaws.com" }
    Condition = {
      StringEquals = { "aws:SourceAccount" = local.account }
      ArnLike      = { "aws:SourceArn" = "${local.runtime_arn_prefix}:runtime/${local.agent}_chat_image-*" }
    }
  }] })
}

resource "aws_iam_role_policy" "chat_sender" {
  count = local.chat_mailbox ? 1 : 0
  name  = "execution"
  role  = aws_iam_role.chat_sender[0].id
  policy = jsonencode({ Version = "2012-10-17", Statement = concat(local.runtime_execution.Statement, [
    { Effect = "Allow", Action = ["s3:GetObject", "s3:GetObjectVersion"], Resource = ["${aws_s3_bucket.artifacts.arn}/meetings-agent/chat/*", "${aws_s3_bucket.artifacts.arn}/meetings-agent/bootstrap.zip"] }
    ], local.chat_delivery_enabled ? [
    { Effect = "Allow", Action = concat(["secretsmanager:GetSecretValue"], var.graph_send_auth_mode == "delegated" ? ["secretsmanager:PutSecretValue", "secretsmanager:UpdateSecretVersionStage"] : []), Resource = [var.graph_send_secret_arn] },
    { Effect = "Allow", Action = ["dynamodb:GetItem", "dynamodb:PutItem", "dynamodb:UpdateItem"], Resource = [aws_dynamodb_table.chat_delivery[0].arn] }
  ] : []) })
}
