resource "aws_bedrockagentcore_agent_runtime" "chat" {
  count              = var.engine == "anthropic" ? 1 : 0
  description        = "Browser chat for the meetings concierge"
  agent_runtime_name = "${local.agent}_chat"
  role_arn           = local.chat_delivery_enabled ? aws_iam_role.chat_sender[0].arn : aws_iam_role.runtime.arn
  environment_variables = merge(local.model_environment, {
    ENGINE                = "concierge"
    ACCOR_CASE_TABLE      = aws_dynamodb_table.case_state.name
    ENABLE_CASE_SIMULATOR = "0"
  }, local.chat_mail_environment, local.chat_guardrail_environment, local.runtime_telemetry_environment)

  agent_runtime_artifact {
    container_configuration {
      container_uri = var.runtime_image_uri
    }
  }
  protocol_configuration {
    server_protocol = "HTTP"
  }
  network_configuration {
    network_mode = "PUBLIC"
  }

  lifecycle {
    # Update the image and its matching environment atomically. Reusing a
    # legacy S3 artifact during the role change can fail ZIP validation.
    precondition {
      condition     = local.chat_guardrails_valid && local.reasoning_guardrail_valid
      error_message = "Supply versioned moderation and grounding configuration from bootstrap before hosting the chat."
    }
  }
  depends_on = [aws_iam_role_policy.runtime, aws_iam_role_policy.chat_sender, aws_iam_role_policy.chat_guardrails, aws_iam_role_policy.case_state]
}
