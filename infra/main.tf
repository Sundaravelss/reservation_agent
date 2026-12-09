terraform {
  required_version = ">= 1.10, < 2.0"
  required_providers {
    aws = {
      source  = "hashicorp/aws"
      version = "~> 6.50"
    }
  }
  backend "s3" {
    use_lockfile = true
  }
}

provider "aws" {
  default_tags {
    tags = { Project = "accor-meetings" }
  }
}

data "aws_partition" "current" {}
data "aws_region" "current" {}
data "aws_caller_identity" "current" {}

locals {
  partition          = data.aws_partition.current.partition
  region             = data.aws_region.current.region
  account            = data.aws_caller_identity.current.account_id
  name               = "accor-meetings"
  agent              = "accor_meetings"
  boundary           = "arn:${local.partition}:iam::${local.account}:policy/accor-meetings-execution-boundary"
  logs               = "arn:${local.partition}:logs:${local.region}:${local.account}:log-group"
  agent_log          = "${local.logs}:/aws/bedrock-agentcore/runtimes/${local.agent}_image-*"
  runtime_arn_prefix = "arn:${local.partition}:bedrock-agentcore:${local.region}:${local.account}"

  model_environment = var.engine == "bedrock" ? tomap({ BEDROCK_MODEL_ID = var.bedrock_model_id }) : merge({
    ANTHROPIC_SECRET_ARN = var.anthropic_secret_arn
  }, var.anthropic_workspace_id == "" ? {} : { ANTHROPIC_WORKSPACE_ID = var.anthropic_workspace_id })
}

resource "aws_s3_bucket" "artifacts" {
  bucket = "${local.name}-artifacts-${local.account}-${local.region}"
}

resource "aws_s3_bucket_public_access_block" "artifacts" {
  bucket                  = aws_s3_bucket.artifacts.id
  block_public_acls       = true
  block_public_policy     = true
  ignore_public_acls      = true
  restrict_public_buckets = true
}

resource "aws_s3_bucket_versioning" "artifacts" {
  bucket = aws_s3_bucket.artifacts.id
  versioning_configuration {
    status = "Enabled"
  }
}

# Migration: stop managing the old deployment ZIP without deleting it, so any
# previously deployed AgentCore version can still be restored.
removed {
  from = aws_s3_object.bootstrap
  lifecycle {
    destroy = false
  }
}

# AgentCore does not support in-place changes of artifact type. Leave the
# original qualification runtime and its endpoints intact, outside this state.
removed {
  from = aws_bedrockagentcore_agent_runtime_endpoint.release
  lifecycle {
    destroy = false
  }
}

removed {
  from = aws_bedrockagentcore_agent_runtime.meetings
  lifecycle {
    destroy = false
  }
}

resource "aws_bedrockagentcore_agent_runtime" "meetings_image" {
  agent_runtime_name = "${local.agent}_image"
  role_arn           = aws_iam_role.runtime.arn
  environment_variables = merge(local.model_environment, {
    ENGINE                = var.engine
    ENABLE_CASE_SIMULATOR = var.enable_case_simulator ? "1" : "0"
  }, local.runtime_telemetry_environment)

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
    prevent_destroy = true
    # Release gates own the application version and its paired model configuration.
    ignore_changes = [agent_runtime_artifact, environment_variables]
    precondition {
      condition = var.engine == "bedrock" ? (
        trimspace(var.bedrock_model_id) != "" && length(var.bedrock_model_arns) > 0
      ) : var.anthropic_secret_arn != ""
      error_message = "Supply a model ID and its authorized ARNs for Bedrock, or the Secrets Manager ARN for Anthropic."
    }
  }
  depends_on = [aws_iam_role_policy.runtime]
}

resource "aws_bedrockagentcore_agent_runtime_endpoint" "release_image" {
  for_each              = toset(["STAGING", "LIVE"])
  name                  = each.key
  agent_runtime_id      = aws_bedrockagentcore_agent_runtime.meetings_image.agent_runtime_id
  agent_runtime_version = aws_bedrockagentcore_agent_runtime.meetings_image.agent_runtime_version
  lifecycle {
    ignore_changes = [agent_runtime_version]
  }
}

resource "aws_s3_bucket_policy" "tls" {
  bucket = aws_s3_bucket.artifacts.id
  policy = jsonencode({
    Version = "2012-10-17"
    Statement = [{
      Effect    = "Deny", Principal = "*", Action = "s3:*"
      Resource  = [aws_s3_bucket.artifacts.arn, "${aws_s3_bucket.artifacts.arn}/*"]
      Condition = { Bool = { "aws:SecureTransport" = "false" } }
    }]
  })
  depends_on = [aws_s3_bucket_public_access_block.artifacts]
}
