mock_provider "aws" {
  mock_data "aws_caller_identity" { defaults = { account_id = "123456789012" } }
  mock_data "aws_region" { defaults = { region = "eu-west-1" } }
  mock_data "aws_partition" { defaults = { partition = "aws" } }
  mock_resource "aws_s3_bucket" { defaults = { arn = "arn:aws:s3:::accor-meetings-tfstate-123456789012-eu-west-1" } }
  mock_resource "aws_iam_policy" { defaults = { arn = "arn:aws:iam::123456789012:policy/accor-meetings-execution-boundary" } }
}
run "local_only" {
  command = plan
  assert {
    condition     = length(aws_iam_role.github) == 0 && length(aws_iam_openid_connect_provider.github) == 0
    error_message = "A local bootstrap must not trust any GitHub repository."
  }
}
run "github_deployment" {
  command = apply
  variables {
    github_oidc_repo_subject   = "repo:example@123/meetings@456"
    existing_oidc_provider_arn = "arn:aws:iam::123456789012:oidc-provider/token.actions.githubusercontent.com"
    graph_send_auth_mode       = "delegated"
    graph_send_secret_arn      = "arn:aws:secretsmanager:eu-west-1:123456789012:secret:sender-example"
    bedrock_model_arns         = ["arn:aws:bedrock:eu-west-1::foundation-model/amazon.nova-lite-v1:0"]
  }
  assert {
    condition     = jsondecode(aws_iam_role.github["infrastructure"].assume_role_policy).Statement[0].Condition.StringEquals["token.actions.githubusercontent.com:sub"] == "repo:example@123/meetings@456:ref:refs/heads/main"
    error_message = "Infrastructure access must be restricted to the exact repository's main branch."
  }
  assert {
    condition     = alltrue([for k in ["staging", "production"] : jsondecode(aws_iam_role.github[k].assume_role_policy).Statement[0].Condition.StringEquals["token.actions.githubusercontent.com:sub"] == "repo:example@123/meetings@456:environment:${k}"])
    error_message = "Release roles must bind to separate GitHub environments."
  }
  assert {
    condition     = jsondecode(aws_iam_role.github["chat"].assume_role_policy).Statement[0].Condition.StringEquals["token.actions.githubusercontent.com:sub"] == "repo:example@123/meetings@456:environment:production" && length(aws_iam_role_policy.chat[0].policy) <= 10240
    error_message = "Chat deployment requires the production environment and an IAM policy within the role quota."
  }
  assert {
    condition = alltrue([for action in ["secretsmanager:PutSecretValue", "secretsmanager:UpdateSecretVersionStage"] :
      length([for rule in jsondecode(aws_iam_policy.boundary.policy).Statement : rule if try(contains(rule.Action, action), false) && try(one(rule.Resource), "") == var.graph_send_secret_arn && try(rule.Condition.ArnEquals["aws:PrincipalArn"], "") == local.roles["chat-runtime"]]) == 1
    ])
    error_message = "The runtime boundary must restrict token-cache writes to the dedicated sender and its exact secret."
  }
  assert {
    condition     = length(aws_iam_role_policy.infrastructure[0].policy) <= 10240 && length(aws_iam_policy.boundary.policy) <= 6144
    error_message = "Generated policies exceed AWS size quotas."
  }
}
