# Exact versioned resources are created in administrative bootstrap. CI can only
# consume their identifiers; runtime permission is separately bounded by IAM.
variable "moderation_guardrail_arn" {
  description = "Exact Bedrock moderation guardrail ARN returned by bootstrap."
  type        = string
  default     = ""
  validation {
    condition     = var.moderation_guardrail_arn == "" || can(regex("^arn:aws:bedrock:[a-z0-9-]+:[0-9]{12}:guardrail/[a-z0-9]+$", var.moderation_guardrail_arn))
    error_message = "Supply the exact moderation guardrail ARN, not a wildcard or name."
  }
}

variable "moderation_guardrail_version" {
  description = "Immutable moderation version (never DRAFT)."
  type        = string
  default     = ""
  validation {
    condition     = var.moderation_guardrail_arn == "" ? var.moderation_guardrail_version == "" : can(regex("^[1-9][0-9]{0,7}$", var.moderation_guardrail_version))
    error_message = "Supply a numeric version when a moderation guardrail ARN is configured."
  }
}

variable "grounding_guardrail_arn" {
  description = "Exact separate contextual grounding guardrail ARN returned by bootstrap."
  type        = string
  default     = ""
  validation {
    condition     = var.grounding_guardrail_arn == "" || can(regex("^arn:aws:bedrock:[a-z0-9-]+:[0-9]{12}:guardrail/[a-z0-9]+$", var.grounding_guardrail_arn))
    error_message = "Supply the exact grounding guardrail ARN, not a wildcard or name."
  }
}

variable "grounding_guardrail_version" {
  type    = string
  default = ""
  validation {
    condition     = var.grounding_guardrail_arn == "" ? var.grounding_guardrail_version == "" : can(regex("^[1-9][0-9]{0,7}$", var.grounding_guardrail_version))
    error_message = "Supply a numeric version when a grounding guardrail ARN is configured."
  }
}

variable "reasoning_guardrail_arn" {
  description = "Optional existing Automated Reasoning guardrail ARN in a supported EU region."
  type        = string
  default     = ""
  validation {
    condition     = var.reasoning_guardrail_arn == "" || can(regex("^arn:aws:bedrock:(eu-central-1|eu-west-1|eu-west-3):[0-9]{12}:guardrail/[a-z0-9]+$", var.reasoning_guardrail_arn))
    error_message = "Supply the exact reasoning guardrail ARN from Frankfurt, Ireland or Paris."
  }
}

variable "reasoning_guardrail_version" {
  type    = string
  default = ""
  validation {
    condition     = var.reasoning_guardrail_arn == "" ? var.reasoning_guardrail_version == "" : can(regex("^[1-9][0-9]{0,7}$", var.reasoning_guardrail_version))
    error_message = "Supply a numeric version with the optional reasoning guardrail."
  }
}

variable "reasoning_policy_arn" {
  description = "Exact versioned Automated Reasoning policy ARN attached to the optional guardrail."
  type        = string
  default     = ""
  validation {
    condition     = var.reasoning_guardrail_arn == "" ? var.reasoning_policy_arn == "" : can(regex("^arn:aws:bedrock:(eu-central-1|eu-west-1|eu-west-3):[0-9]{12}:automated-reasoning-policy/[a-z0-9]+:[1-9][0-9]{0,7}$", var.reasoning_policy_arn))
    error_message = "Supply the exact versioned reasoning policy ARN with its guardrail."
  }
}

locals {
  guardrail_regions  = ["eu-central-1", "eu-west-1", "eu-west-3", "eu-north-1"]
  guardrail_profiles = [for region in local.guardrail_regions : "arn:${local.partition}:bedrock:${region}:${local.account}:guardrail-profile/eu.guardrail.v1:0"]
  guardrail_prefix   = "arn:${local.partition}:bedrock:${local.region}:${local.account}:guardrail/"
  chat_guardrails_valid = (
    contains(local.guardrail_regions, local.region) &&
    startswith(var.moderation_guardrail_arn, local.guardrail_prefix) &&
    startswith(var.grounding_guardrail_arn, local.guardrail_prefix) &&
    var.moderation_guardrail_arn != var.grounding_guardrail_arn &&
    var.moderation_guardrail_version != "" && var.grounding_guardrail_version != ""
  )
  reasoning_guardrail_valid = var.reasoning_guardrail_arn == "" ? true : try(
    split(":", var.reasoning_guardrail_arn)[4] == local.account &&
    split(":", var.reasoning_policy_arn)[4] == local.account &&
    split(":", var.reasoning_guardrail_arn)[3] == split(":", var.reasoning_policy_arn)[3] &&
    !contains([var.moderation_guardrail_arn, var.grounding_guardrail_arn], var.reasoning_guardrail_arn),
  false)
  chat_guardrail_environment = merge({
    ACCOR_GUARDRAIL_REQUIRED          = "1"
    ACCOR_GUARDRAIL_ID                = var.moderation_guardrail_arn
    ACCOR_GUARDRAIL_VERSION           = var.moderation_guardrail_version
    ACCOR_GROUNDING_REQUIRED          = "1"
    ACCOR_GROUNDING_GUARDRAIL_ID      = var.grounding_guardrail_arn
    ACCOR_GROUNDING_GUARDRAIL_VERSION = var.grounding_guardrail_version
    }, var.reasoning_guardrail_arn == "" ? {} : {
    ACCOR_REASONING_GUARDRAIL_ID      = var.reasoning_guardrail_arn
    ACCOR_REASONING_GUARDRAIL_VERSION = var.reasoning_guardrail_version
    ACCOR_REASONING_REGION            = split(":", var.reasoning_guardrail_arn)[3]
  })
}

resource "aws_iam_role_policy" "chat_guardrails" {
  count = var.engine == "anthropic" ? 1 : 0
  name  = "concierge-guardrails"
  role  = local.chat_delivery_enabled ? aws_iam_role.chat_sender[0].id : aws_iam_role.runtime.id
  policy = jsonencode({ Version = "2012-10-17", Statement = concat([
    {
      Effect   = "Allow"
      Action   = ["bedrock:ApplyGuardrail"]
      Resource = concat([var.moderation_guardrail_arn, var.grounding_guardrail_arn], local.guardrail_profiles, var.reasoning_guardrail_arn == "" ? [] : [var.reasoning_guardrail_arn])
    }
    ], var.reasoning_policy_arn == "" ? [] : [{
      Effect   = "Allow"
      Action   = ["bedrock:InvokeAutomatedReasoningPolicy"]
      Resource = [var.reasoning_policy_arn]
  }]) })

  lifecycle {
    create_before_destroy = true
    precondition {
      condition     = local.chat_guardrails_valid && local.reasoning_guardrail_valid
      error_message = "Hosted concierge requires distinct, versioned moderation/grounding guardrails from administrative bootstrap; optional reasoning must be in the same account."
    }
  }
}
