mock_provider "aws" {
  mock_data "aws_caller_identity" { defaults = { account_id = "123456789012" } }
  mock_data "aws_region" { defaults = { region = "eu-west-1" } }
  mock_data "aws_partition" { defaults = { partition = "aws" } }
  mock_resource "aws_bedrock_guardrail" { defaults = { guardrail_arn = "arn:aws:bedrock:eu-west-1:123456789012:guardrail/mockguardrail123" } }
  mock_resource "aws_bedrock_guardrail_version" { defaults = { version = "1" } }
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
    github_oidc_repo_subject    = "repo:example@123/meetings@456"
    existing_oidc_provider_arn  = "arn:aws:iam::123456789012:oidc-provider/token.actions.githubusercontent.com"
    graph_send_auth_mode        = "delegated"
    graph_send_secret_arn       = "arn:aws:secretsmanager:eu-west-1:123456789012:secret:sender-example"
    bedrock_model_arns          = ["arn:aws:bedrock:eu-west-1::foundation-model/amazon.nova-lite-v1:0"]
    chat_gateway_arn            = "arn:aws:bedrock-agentcore:eu-west-1:123456789012:gateway/example123"
    langfuse_secret_arn         = "arn:aws:secretsmanager:eu-west-1:123456789012:secret:langfuse-example"
    reasoning_guardrail_arn     = "arn:aws:bedrock:eu-west-3:123456789012:guardrail/reasoning123"
    reasoning_guardrail_version = "2"
    reasoning_policy_arn        = "arn:aws:bedrock:eu-west-3:123456789012:automated-reasoning-policy/policy123:1"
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
    condition     = jsondecode(aws_iam_role.github["chat"].assume_role_policy).Statement[0].Condition.StringEquals["token.actions.githubusercontent.com:sub"] == "repo:example@123/meetings@456:ref:refs/heads/main" && length(aws_iam_role_policy.chat[0].policy) <= 10240
    error_message = "Chat deployment requires the production environment and an IAM policy within the role quota."
  }
  assert {
    condition     = alltrue([for repository in aws_ecr_repository.images : repository.image_tag_mutability == "IMMUTABLE" && repository.image_scanning_configuration[0].scan_on_push])
    error_message = "Both image repositories must use immutable tags and scan new releases."
  }
  assert {
    condition     = length([for statement in jsondecode(aws_iam_policy.boundary.policy).Statement : statement if contains(statement.Action, "ecr:BatchGetImage") && statement.Resource == [local.ecr_runtime_repo]]) == 1
    error_message = "AgentCore runtime pull must be restricted to its own repository."
  }
  assert {
    condition     = length(aws_iam_role_policy.infrastructure[0].policy) <= 10240 && length(aws_iam_policy.boundary.policy) <= 6144
    error_message = "Generated policies exceed AWS size quotas."
  }
  assert {
    condition = alltrue([for policy in [aws_iam_policy.chat_proxy_boundary[0].policy, aws_iam_role_policy.chat[0].policy] : (
      length([for statement in jsondecode(policy).Statement : statement if contains(statement.Action, "bedrock-agentcore:InvokeGateway")]) == 1 &&
      alltrue([for statement in jsondecode(policy).Statement : statement.Resource == [var.chat_gateway_arn] if contains(statement.Action, "bedrock-agentcore:InvokeGateway")])
    )])
    error_message = "The browser proxy and release role may invoke only the exact configured gateway."
  }
  assert {
    condition     = length([for statement in jsondecode(aws_iam_policy.boundary.policy).Statement : statement if contains(statement.Action, "bedrock:InvokeAutomatedReasoningPolicy")]) == 1 && alltrue([for statement in jsondecode(aws_iam_policy.boundary.policy).Statement : statement.Resource == [var.reasoning_policy_arn] if contains(statement.Action, "bedrock:InvokeAutomatedReasoningPolicy")])
    error_message = "Automated Reasoning invocation must be scoped to a specific published policy."
  }
}

run "guardrail_configuration" {
  command   = apply
  state_key = "guardrail-configuration"
  override_resource {
    target = aws_bedrock_guardrail.moderation
    values = { guardrail_arn = "arn:aws:bedrock:eu-west-1:123456789012:guardrail/moderation123" }
  }
  override_resource {
    target = aws_bedrock_guardrail.grounding
    values = { guardrail_arn = "arn:aws:bedrock:eu-west-1:123456789012:guardrail/grounding123" }
  }
  override_resource {
    target = aws_bedrock_guardrail_version.moderation
    values = { version = "1" }
  }
  override_resource {
    target = aws_bedrock_guardrail_version.grounding
    values = { version = "2" }
  }
  assert {
    condition     = aws_bedrock_guardrail.moderation.content_policy_config[0].tier_config[0].tier_name == "STANDARD" && aws_bedrock_guardrail.moderation.cross_region_config[0].guardrail_profile_identifier == "arn:aws:bedrock:eu-west-1:123456789012:guardrail-profile/eu.guardrail.v1:0"
    error_message = "Prompt leakage requires the Standard tier and EU guardrail profile."
  }
  assert {
    condition     = alltrue([for category in ["HATE", "INSULTS", "SEXUAL", "VIOLENCE", "MISCONDUCT", "PROMPT_ATTACK"] : contains(aws_bedrock_guardrail.moderation.content_policy_config[0].filters_config[*].type, category)])
    error_message = "Required harm and prompt-attack categories must be configured."
  }
  assert {
    condition     = alltrue([for entity in ["EMAIL", "PHONE", "PASSWORD", "PIN", "AWS_SECRET_KEY", "CREDIT_DEBIT_CARD_NUMBER", "INTERNATIONAL_BANK_ACCOUNT_NUMBER"] : contains(aws_bedrock_guardrail.moderation.sensitive_information_policy_config[0].pii_entities_config[*].type, entity)])
    error_message = "Sensitive personal and financial/credential identifiers must be blocked."
  }
  assert {
    condition     = length(aws_bedrock_guardrail.moderation.topic_policy_config[0].topics_config) == 4 && aws_bedrock_guardrail.moderation.word_policy_config[0].managed_word_lists_config[0].type == "PROFANITY"
    error_message = "Denied business topics and managed profanity moderation must be present."
  }
  assert {
    condition     = alltrue([for item in aws_bedrock_guardrail.grounding.contextual_grounding_policy_config[0].filters_config : item.threshold == (item.type == "GROUNDING" ? 0.01 : 0.7)]) && toset(aws_bedrock_guardrail.grounding.contextual_grounding_policy_config[0].filters_config[*].type) == toset(["GROUNDING", "RELEVANCE"])
    error_message = "Grounding and relevance must be evaluated at the chosen initial thresholds."
  }
  assert {
    condition     = output.chat_guardrails.moderation_guardrail_version == "1" && output.chat_guardrails.grounding_guardrail_version == "2" && aws_bedrock_guardrail_version.moderation.skip_destroy && aws_bedrock_guardrail_version.grounding.skip_destroy
    error_message = "Published guardrail versions must be pinned and retained for rollback."
  }
  assert {
    condition     = length([for statement in jsondecode(aws_iam_policy.boundary.policy).Statement : statement if contains(statement.Action, "bedrock:ApplyGuardrail")]) == 1 && strcontains(aws_iam_policy.boundary.policy, aws_bedrock_guardrail.moderation.guardrail_arn) && strcontains(aws_iam_policy.boundary.policy, aws_bedrock_guardrail.grounding.guardrail_arn) && length(aws_iam_policy.boundary.policy) <= 6144
    error_message = "The administrative boundary must authorize exact guardrail resources and fit IAM policy size."
  }
}
