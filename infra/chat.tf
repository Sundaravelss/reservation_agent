resource "aws_bedrockagentcore_agent_runtime" "chat" {
  count              = var.engine == "anthropic" ? 1 : 0
  description        = "Browser chat for the meetings concierge"
  agent_runtime_name = "${local.agent}_chat"
  role_arn           = local.chat_delivery_enabled ? aws_iam_role.chat_sender[0].arn : aws_iam_role.runtime.arn
  environment_variables = merge(local.model_environment, {
    ENGINE                = "concierge"
    ACCOR_LOCAL_DB        = "/tmp/accor-agentcore-chat.sqlite"
    ENABLE_CASE_SIMULATOR = "0"
  }, local.chat_mail_environment)

  agent_runtime_artifact {
    code_configuration {
      code {
        s3 {
          bucket     = aws_s3_object.bootstrap.bucket
          prefix     = aws_s3_object.bootstrap.key
          version_id = aws_s3_object.bootstrap.version_id
        }
      }
      entry_point = ["runtime.py"]
      runtime     = "PYTHON_3_12"
    }
  }
  protocol_configuration {
    server_protocol = "HTTP"
  }
  network_configuration {
    network_mode = "PUBLIC"
  }

  lifecycle {
    # Releases own the code artifact. Terraform owns the mailbox toggle and role.
    ignore_changes = [agent_runtime_artifact]
  }
  depends_on = [aws_iam_role_policy.runtime, aws_iam_role_policy.chat_sender]
}
