variable "langfuse_secret_arn" {
  description = "Optional exact ARN of the Langfuse OTLP credential secret."
  type        = string
  default     = ""
  validation {
    condition = var.langfuse_secret_arn == "" || can(regex(
    "^arn:[^:]+:secretsmanager:[a-z0-9-]+:[0-9]{12}:secret:[a-zA-Z0-9/_+=.@-]+$", var.langfuse_secret_arn))
    error_message = "Supply an exact Secrets Manager ARN."
  }
}

locals {
  runtime_telemetry_permissions = var.langfuse_secret_arn == "" ? [] : [{
    Effect    = "Allow", Action = ["secretsmanager:GetSecretValue"], Resource = [var.langfuse_secret_arn]
    Condition = { ArnEquals = { "aws:PrincipalArn" = [for name, arn in local.roles : arn if contains(["runtime", "chat-runtime"], name)] } }
  }]
}
