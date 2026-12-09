mock_provider "aws" {
  mock_data "aws_caller_identity" {
    defaults = { account_id = "123456789012" }
  }
  mock_data "aws_region" {
    defaults = { region = "eu-west-1" }
  }
  mock_data "aws_partition" {
    defaults = { partition = "aws" }
  }
  mock_resource "aws_iam_role" {
    defaults = { arn = "arn:aws:iam::123456789012:role/accor-meetings-example" }
  }
  mock_resource "aws_lambda_function" {
    defaults = { arn = "arn:aws:lambda:eu-west-1:123456789012:function:accor-meetings-worker" }
  }
  mock_resource "aws_cloudwatch_log_group" {
    defaults = { arn = "arn:aws:logs:eu-west-1:123456789012:log-group:accor" }
  }
}

run "bedrock_without_graph" {
  command = apply
  variables {
    bedrock_model_id   = "amazon.nova-lite-v1:0"
    bedrock_model_arns = ["arn:aws:bedrock:eu-west-1::foundation-model/amazon.nova-lite-v1:0"]
  }
  assert {
    condition     = jsondecode(aws_sfn_state_machine.meetings.definition).States.Source.Choices[0].Next == "GraphUnavailable"
    error_message = "A missing mailbox must fail explicitly before entering Lambda."
  }
  assert {
    condition     = aws_bedrockagentcore_agent_runtime.meetings.environment_variables["BEDROCK_MODEL_ID"] == var.bedrock_model_id
    error_message = "The Bedrock runtime must receive the authorized model."
  }
}

run "anthropic_with_graph" {
  command = plan
  variables {
    engine               = "anthropic"
    anthropic_secret_arn = "arn:aws:secretsmanager:eu-west-1:123456789012:secret:anthropic-example"
    graph_secret_arn     = "arn:aws:secretsmanager:eu-west-1:123456789012:secret:graph-example"
  }
  assert {
    condition     = jsondecode(aws_sfn_state_machine.meetings.definition).States.ReadGraph.Next == "Qualify"
    error_message = "The configured Graph path must pass the retrieved text to qualification."
  }
  assert {
    condition     = aws_lambda_function.worker.environment[0].variables["GRAPH_SECRET"] == var.graph_secret_arn
    error_message = "The worker must receive the configured Graph secret ARN."
  }
  assert {
    condition     = contains(jsondecode(aws_iam_role_policy.runtime.policy).Statement[*].Action, "secretsmanager:GetSecretValue")
    error_message = "The runtime must be authorized to read its Anthropic secret."
  }
}

run "configured_chat_send" {
  command = apply
  variables {
    engine                   = "anthropic"
    anthropic_secret_arn     = "arn:aws:secretsmanager:eu-west-1:123456789012:secret:anthropic-example"
    graph_send_secret_arn    = "arn:aws:secretsmanager:eu-west-1:123456789012:secret:graph-send-example"
    graph_allowed_recipients = ["reviewer@example.test"]
  }
  assert {
    condition     = aws_bedrockagentcore_agent_runtime.chat[0].environment_variables["GRAPH_SEND_AUTH_MODE"] == "application" && !strcontains(aws_iam_role_policy.chat_sender[0].policy, "secretsmanager:PutSecretValue")
    error_message = "The application sender must only read its own credential."
  }
  assert {
    condition     = length(aws_iam_role.chat_sender) == 1 && aws_dynamodb_table.chat_delivery[0].hash_key == "delivery_id" && aws_bedrockagentcore_agent_runtime.chat[0].environment_variables["GRAPH_ALLOWED_RECIPIENTS"] == "reviewer@example.test"
    error_message = "Chat delivery needs an isolated IAM role, durable delivery IDs and the exact allowlist."
  }
  assert {
    condition     = !strcontains(aws_iam_role_policy.runtime.policy, var.graph_send_secret_arn) && !contains(keys(aws_bedrockagentcore_agent_runtime.meetings.environment_variables), "GRAPH_SEND_SECRET_ARN")
    error_message = "The qualification runtime must stay isolated from the sending credential."
  }
}

run "personal_outlook" {
  command = apply
  variables {
    engine                   = "anthropic"
    anthropic_secret_arn     = "arn:aws:secretsmanager:eu-west-1:123456789012:secret:anthropic-example"
    graph_send_auth_mode     = "delegated"
    graph_send_secret_arn    = "arn:aws:secretsmanager:eu-west-1:123456789012:secret:owner-mailbox-example"
    graph_allowed_recipients = ["reviewer@example.test"]
  }
  assert {
    condition = aws_bedrockagentcore_agent_runtime.chat[0].environment_variables["GRAPH_SEND_AUTH_MODE"] == "delegated" && alltrue([
      for action in ["secretsmanager:PutSecretValue", "secretsmanager:UpdateSecretVersionStage"] :
      length([for rule in jsondecode(aws_iam_role_policy.chat_sender[0].policy).Statement : rule if try(contains(rule.Action, action), false) && try(one(rule.Resource), "") == var.graph_send_secret_arn]) == 1
    ])
    error_message = "Only the personal sender's exact token-cache secret may be rotated."
  }
}

run "personal_outlook_awaiting_consent" {
  command = apply
  variables {
    engine                = "anthropic"
    anthropic_secret_arn  = "arn:aws:secretsmanager:eu-west-1:123456789012:secret:anthropic-example"
    graph_send_auth_mode  = "delegated"
    graph_send_secret_arn = "arn:aws:secretsmanager:eu-west-1:123456789012:secret:owner-mailbox-example"
  }
  assert {
    condition     = length(aws_dynamodb_table.chat_delivery) == 1 && !strcontains(aws_iam_role_policy.chat_sender[0].policy, var.graph_send_secret_arn) && !contains(keys(aws_bedrockagentcore_agent_runtime.chat[0].environment_variables), "GRAPH_SEND_SECRET_ARN")
    error_message = "Staging the empty owner credential must preserve the ledger without enabling mailbox permissions."
  }
}
