variable "engine" {
  type    = string
  default = "bedrock"
  validation {
    condition     = contains(["bedrock", "anthropic"], var.engine)
    error_message = "Choose bedrock or anthropic."
  }
}

variable "bedrock_model_id" {
  type    = string
  default = ""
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

variable "anthropic_workspace_id" {
  type    = string
  default = ""
}

variable "enable_case_simulator" {
  type    = bool
  default = false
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

variable "graph_allowed_recipients" {
  description = "Explicit permitted test recipients. An empty set disables sending while retaining the delivery ledger."
  type        = set(string)
  default     = []
  validation {
    condition     = alltrue([for email in var.graph_allowed_recipients : can(regex("^[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+[.][A-Za-z]{2,}$", email))])
    error_message = "Each recipient must be an individual email address."
  }
  validation {
    condition     = length(var.graph_allowed_recipients) == 0 || (var.engine == "anthropic" && var.graph_send_secret_arn != "")
    error_message = "Recipient delivery requires the dedicated concierge runtime and a Graph sending secret."
  }
}

variable "runtime_image_uri" {
  description = "ECR runtime image pinned to an immutable SHA256 digest. Build/publish after bootstrap."
  type        = string
  validation {
    condition     = can(regex("^[0-9]{12}[.]dkr[.]ecr[.][a-z0-9-]+[.]amazonaws[.]com/accor-meetings-runtime@sha256:[0-9a-f]{64}$", var.runtime_image_uri))
    error_message = "Use the private runtime repository's immutable image digest."
  }
}
