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
