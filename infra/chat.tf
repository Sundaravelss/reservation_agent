resource "aws_bedrockagentcore_agent_runtime" "chat" {
  count              = var.engine == "anthropic" ? 1 : 0
  description        = "Browser chat for the meetings concierge"
  agent_runtime_name = "${local.agent}_chat"
  role_arn           = aws_iam_role.runtime.arn
  environment_variables = merge(local.model_environment, {
    ENGINE                = "concierge"
    ACCOR_LOCAL_DB        = "/tmp/accor-agentcore-chat.sqlite"
    ENABLE_CASE_SIMULATOR = "0"
  })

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
    # Release gates own the application version and its paired model configuration.
    ignore_changes = [agent_runtime_artifact, environment_variables]
  }
  depends_on = [aws_iam_role_policy.runtime]
}
