# Optional second export destination. The runtime obtains credentials at startup;
# their values never enter Terraform state or the image.
variable "langfuse_secret_arn" {
  description = "Optional exact Secrets Manager ARN for Langfuse OTLP credentials."
  type        = string
  default     = ""
  validation {
    condition = var.langfuse_secret_arn == "" || can(regex(
    "^arn:[^:]+:secretsmanager:[a-z0-9-]+:[0-9]{12}:secret:[a-zA-Z0-9/_+=.@-]+$", var.langfuse_secret_arn))
    error_message = "Supply an exact Secrets Manager ARN."
  }
}

locals {
  runtime_telemetry_environment = merge({
    AGENT_OBSERVABILITY_ENABLED          = "true"
    AWS_GENAI_CONTENT_EXTRACTION_OPT_OUT = "true"
    }, var.langfuse_secret_arn == "" ? {} : {
    ACCOR_LANGFUSE_SECRET_ARN = var.langfuse_secret_arn
  })
  runtime_telemetry_permissions = var.langfuse_secret_arn == "" ? [] : [{
    Effect = "Allow", Action = ["secretsmanager:GetSecretValue"], Resource = [var.langfuse_secret_arn]
  }]
}
