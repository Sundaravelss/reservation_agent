terraform {
  required_version = ">= 1.10, < 2"
  required_providers {
    aws = {
      source  = "hashicorp/aws"
      version = "~> 6.0"
    }
  }
}

provider "aws" {}

variable "github_oidc_repo_subject" {
  description = "Exact repo subject prefix, e.g. repo:owner@123/repo@456 for new repositories. Leave empty for local deployment without GitHub trust."
  type        = string
  default     = ""
  validation {
    condition     = var.github_oidc_repo_subject == "" || can(regex("^repo:[A-Za-z0-9._-]+(@[0-9]+)?/[A-Za-z0-9._-]+(@[0-9]+)?$", var.github_oidc_repo_subject))
    error_message = "Supply an exact GitHub repository subject prefix without wildcards, environment or branch."
  }
}
variable "existing_oidc_provider_arn" {
  description = "Existing account-wide GitHub Actions OIDC provider ARN, if present."
  type        = string
  default     = ""
}
variable "bedrock_model_arns" {
  description = "For cross-region inference supply the inference profile and each destination foundation model ARN."
  type        = list(string)
  default     = []
  validation {
    condition = alltrue([for arn in var.bedrock_model_arns :
      can(regex("^arn:[^:]+:bedrock:[a-z0-9-]+:([0-9]{12})?:(foundation-model|inference-profile|application-inference-profile)/[^*?]+$", arn))
    ])
    error_message = "Supply exact Bedrock model or inference profile ARNs."
  }
}
variable "anthropic_secret_arn" {
  type    = string
  default = ""
  validation {
    condition = var.anthropic_secret_arn == "" || can(regex(
    "^arn:[^:]+:secretsmanager:[a-z0-9-]+:[0-9]{12}:secret:[a-zA-Z0-9/_+=.@-]+$", var.anthropic_secret_arn))
    error_message = "Provide an exact Secrets Manager ARN."
  }
}
variable "graph_secret_arn" {
  description = "Optional Secrets Manager ARN for the read-only Graph mailbox."
  type        = string
  default     = ""
  validation {
    condition = var.graph_secret_arn == "" || can(regex(
    "^arn:[^:]+:secretsmanager:[a-z0-9-]+:[0-9]{12}:secret:[a-zA-Z0-9/_+=.@-]+$", var.graph_secret_arn))
    error_message = "Provide an exact Secrets Manager ARN."
  }
}


variable "graph_send_auth_mode" {
  description = "Graph sender authorization. Delegated mode rotates only the connected mailbox token cache."
  type        = string
  default     = "application"
  validation {
    condition     = contains(["application", "delegated"], var.graph_send_auth_mode)
    error_message = "Use application for a mailbox-scoped service principal or delegated for a connected Outlook account."
  }
}

variable "graph_send_secret_arn" {
  description = "Optional exact Secrets Manager ARN for the dedicated Graph sending application."
  type        = string
  default     = ""
  validation {
    condition     = var.graph_send_secret_arn == "" || can(regex("^arn:[^:]+:secretsmanager:[a-z0-9-]+:[0-9]{12}:secret:[a-zA-Z0-9/_+=.@-]+$", var.graph_send_secret_arn))
    error_message = "Supply an exact Secrets Manager ARN for the sending application."
  }
}

data "aws_caller_identity" "current" {}
data "aws_region" "current" {}
data "aws_partition" "current" {}

locals {
  partition = data.aws_partition.current.partition
  region    = data.aws_region.current.region
  account   = data.aws_caller_identity.current.account_id
  artifact  = "arn:${local.partition}:s3:::accor-meetings-artifacts-${local.account}-${local.region}"
  # Runtime IDs end in ten characters. A trailing '*' would also match every endpoint.
  legacy_runtime = "arn:${local.partition}:bedrock-agentcore:${local.region}:${local.account}:runtime/accor_meetings-??????????"
  runtime        = "arn:${local.partition}:bedrock-agentcore:${local.region}:${local.account}:runtime/accor_meetings_image-??????????"
  lambda         = "arn:${local.partition}:lambda:${local.region}:${local.account}:function:accor-meetings-worker"
  flow           = "arn:${local.partition}:states:${local.region}:${local.account}:stateMachine:accor-meetings"
  roles          = { for name in ["runtime", "worker", "flow", "chat-runtime"] : name => "arn:${local.partition}:iam::${local.account}:role/accor-meetings-${name}" if name != "chat-runtime" || var.graph_send_secret_arn != "" }
  logs           = "arn:${local.partition}:logs:${local.region}:${local.account}:log-group"
  log_groups     = ["${local.logs}:/aws/lambda/accor-meetings-worker", "${local.logs}:/aws/vendedlogs/states/accor-meetings", "${local.logs}:/aws/bedrock-agentcore/runtimes/accor_meetings_image-*"]
  delivery       = ["logs:CreateLogDelivery", "logs:GetLogDelivery", "logs:UpdateLogDelivery", "logs:DeleteLogDelivery", "logs:ListLogDeliveries", "logs:PutResourcePolicy", "logs:DescribeResourcePolicies", "logs:DescribeLogGroups"]
  github         = var.github_oidc_repo_subject != ""
  issuer         = "token.actions.githubusercontent.com"
  provider_arn   = var.existing_oidc_provider_arn != "" ? var.existing_oidc_provider_arn : try(aws_iam_openid_connect_provider.github[0].arn, "")
  subjects = local.github ? {
    infrastructure = "${var.github_oidc_repo_subject}:ref:refs/heads/main"
    staging        = "${var.github_oidc_repo_subject}:environment:staging"
    chat           = "${var.github_oidc_repo_subject}:environment:production"
    production     = "${var.github_oidc_repo_subject}:environment:production"
  } : {}
  model = length(var.bedrock_model_arns) == 0 ? [] : [
    { Effect = "Allow", Action = ["bedrock:InvokeModel"], Resource = var.bedrock_model_arns }
  ]
  anthropic = var.anthropic_secret_arn == "" ? [] : [
    { Effect = "Allow", Action = ["secretsmanager:GetSecretValue"], Resource = [var.anthropic_secret_arn] }
  ]
  graph = var.graph_secret_arn == "" ? [] : [
    { Effect = "Allow", Action = ["secretsmanager:GetSecretValue"], Resource = [var.graph_secret_arn] }
  ]
}

resource "aws_s3_bucket" "state" {
  bucket = "accor-meetings-tfstate-${local.account}-${local.region}"
  lifecycle { prevent_destroy = true }
}
resource "aws_s3_bucket_versioning" "state" {
  bucket = aws_s3_bucket.state.id
  versioning_configuration { status = "Enabled" }
}
resource "aws_s3_bucket_public_access_block" "state" {
  bucket                  = aws_s3_bucket.state.id
  block_public_acls       = true
  ignore_public_acls      = true
  block_public_policy     = true
  restrict_public_buckets = true
}
resource "aws_s3_bucket_server_side_encryption_configuration" "state" {
  bucket = aws_s3_bucket.state.id
  rule {
    apply_server_side_encryption_by_default { sse_algorithm = "AES256" }
  }
}
resource "aws_s3_bucket_policy" "state" {
  bucket = aws_s3_bucket.state.id
  policy = jsonencode({ Version = "2012-10-17", Statement = [{
    Effect    = "Deny", Principal = "*", Action = "s3:*", Resource = [aws_s3_bucket.state.arn, "${aws_s3_bucket.state.arn}/*"]
    Condition = { Bool = { "aws:SecureTransport" = "false" } }
  }] })
}

resource "aws_iam_openid_connect_provider" "github" {
  count          = local.github && var.existing_oidc_provider_arn == "" ? 1 : 0
  url            = "https://${local.issuer}"
  client_id_list = ["sts.amazonaws.com"]
}
resource "aws_iam_role" "github" {
  for_each = local.subjects
  name     = "accor-meetings-ci-${each.key}"
  assume_role_policy = jsonencode({ Version = "2012-10-17", Statement = [{
    Effect    = "Allow", Action = "sts:AssumeRoleWithWebIdentity", Principal = { Federated = local.provider_arn }
    Condition = { StringEquals = { ("${local.issuer}:aud") = "sts.amazonaws.com", ("${local.issuer}:sub") = each.value } }
  }] })
}

# Terraform can edit application role policies. This independently managed ceiling
# prevents those roles from gaining permissions outside their runtime duties.
resource "aws_iam_policy" "boundary" {
  name = "accor-meetings-execution-boundary"
  policy = jsonencode({ Version = "2012-10-17", Statement = concat([
    local.ecr_auth,
    { Effect = "Allow", Action = local.ecr_pull, Resource = [local.ecr_runtime_repo] },
    { Effect = "Allow", Action = ["lambda:InvokeFunction"], Resource = [local.lambda, "${local.lambda}:*"] },
    { Effect = "Allow", Action = ["bedrock-agentcore:InvokeAgentRuntime"], Resource = [local.runtime, "${local.runtime}/runtime-endpoint/LIVE"] },
    { Effect = "Allow", Action = ["s3:GetObject", "s3:GetObjectVersion"], Resource = ["${local.artifact}/meetings-agent/*"] },
    { Effect = "Allow", Action = ["s3:GetBucketLocation", "s3:ListBucket"], Resource = [local.artifact] },
    { Effect = "Allow", Action = ["logs:CreateLogGroup", "logs:CreateLogStream", "logs:PutLogEvents", "logs:DescribeLogStreams"], Resource = concat(local.log_groups, [for group in local.log_groups : "${group}:*"], ["${local.logs}:/aws/bedrock-agentcore/runtimes/accor_meetings_chat_image-*"]) },
    { Effect = "Allow", Action = local.delivery, Resource = ["*"] },
    { Effect = "Allow", Action = ["xray:PutTraceSegments", "xray:PutTelemetryRecords", "xray:GetSamplingRules", "xray:GetSamplingTargets"], Resource = ["*"] },
    { Effect = "Allow", Action = ["cloudwatch:PutMetricData"], Resource = ["*"], Condition = { StringEquals = { "cloudwatch:namespace" = "bedrock-agentcore" } } }
    ], local.model, local.anthropic, local.graph, local.guardrail_boundary, local.case_state_boundary, local.runtime_telemetry_permissions, var.graph_send_secret_arn == "" ? [] : [
    { Effect = "Allow", Action = concat(["secretsmanager:GetSecretValue"], var.graph_send_auth_mode == "delegated" ? ["secretsmanager:PutSecretValue", "secretsmanager:UpdateSecretVersionStage"] : []), Resource = [var.graph_send_secret_arn], Condition = { ArnEquals = { "aws:PrincipalArn" = local.roles["chat-runtime"] } } },
    { Effect = "Allow", Action = ["dynamodb:GetItem", "dynamodb:PutItem", "dynamodb:UpdateItem"], Resource = [local.chat_ledger], Condition = { ArnEquals = { "aws:PrincipalArn" = local.roles["chat-runtime"] } } }
  ]) })
}

output "state_bucket" { value = aws_s3_bucket.state.id }
output "github_roles" { value = { for k, r in aws_iam_role.github : k => r.arn } }
