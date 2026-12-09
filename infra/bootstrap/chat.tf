variable "chat_gateway_arn" {
  description = "Exact optional AgentCore Gateway ARN for protected hosted-chat cutover."
  type        = string
  default     = ""
  validation {
    condition     = var.chat_gateway_arn == "" || can(regex("^arn:aws:bedrock-agentcore:[a-z0-9-]+:[0-9]{12}:gateway/[A-Za-z0-9-]+$", var.chat_gateway_arn))
    error_message = "Use a specific AgentCore Gateway ARN without wildcards."
  }
}

locals {
  chat_mail_queue     = "arn:${local.partition}:sqs:${local.region}:${local.account}:accor-meetings-chat-mail"
  chat_intake_secret  = "arn:${local.partition}:secretsmanager:${local.region}:${local.account}:secret:/accor/meetings/chat-web/graph-intake-??????"
  chat_ledger         = "arn:${local.partition}:dynamodb:${local.region}:${local.account}:table/accor-meetings-chat-delivery"
  chat_name           = "accor-meetings-chat-web"
  chat_stack          = "arn:${local.partition}:cloudformation:${local.region}:${local.account}:stack/${local.chat_name}/*"
  chat_runtime        = "arn:${local.partition}:bedrock-agentcore:${local.region}:${local.account}:runtime/accor_meetings_chat_image-??????????"
  chat_endpoint       = "${local.chat_runtime}/runtime-endpoint/DEFAULT"
  chat_function       = "arn:${local.partition}:lambda:${local.region}:${local.account}:function:${local.chat_name}"
  chat_image_function = "${local.chat_function}-image"
  chat_image_log      = "${local.chat_log}-image"
  chat_role           = "arn:${local.partition}:iam::${local.account}:role/${local.chat_name}-Role-*"
  chat_session_secret = "arn:${local.partition}:secretsmanager:${local.region}:${local.account}:secret:/accor/meetings/chat-web/session-signing-??????"
  chat_secret         = "arn:${local.partition}:secretsmanager:${local.region}:${local.account}:secret:/accor/meetings/chat-web/basic-auth-??????"
  chat_log            = "${local.logs}:/aws/lambda/${local.chat_name}"
  via_cfn             = { "ForAnyValue:StringEquals" = { "aws:CalledVia" = "cloudformation.amazonaws.com" } }
}

resource "aws_iam_policy" "chat_proxy_boundary" {
  count = local.github ? 1 : 0
  name  = "accor-meetings-chat-proxy-boundary"
  lifecycle {
    precondition {
      condition     = var.chat_gateway_arn == "" || startswith(var.chat_gateway_arn, "arn:${local.partition}:bedrock-agentcore:${local.region}:${local.account}:gateway/")
      error_message = "Gateway must be in the same account and region as the chat."
    }
  }
  policy = jsonencode({ Version = "2012-10-17", Statement = concat([
    { Effect = "Allow", Action = ["bedrock-agentcore:InvokeAgentRuntime"], Resource = [local.chat_runtime, local.chat_endpoint] },
    { Effect = "Allow", Action = ["secretsmanager:GetSecretValue"], Resource = concat([local.chat_secret, local.chat_session_secret, local.chat_intake_secret], var.graph_secret_arn == "" ? [] : [var.graph_secret_arn]) },
    { Effect = "Allow", Action = ["sqs:SendMessage", "sqs:ReceiveMessage", "sqs:DeleteMessage", "sqs:GetQueueAttributes"], Resource = [local.chat_mail_queue] },
    { Effect = "Allow", Action = ["logs:CreateLogStream", "logs:PutLogEvents"], Resource = ["${local.chat_log}:*", "${local.chat_image_log}:*"] }
    ], var.chat_gateway_arn == "" ? [] : [
    { Effect = "Allow", Action = ["bedrock-agentcore:InvokeGateway"], Resource = [var.chat_gateway_arn] }
  ]) })
}

resource "aws_iam_role_policy" "chat" {
  count = local.github ? 1 : 0
  role  = aws_iam_role.github["chat"].id
  name  = "release-hosted-chat"
  policy = jsonencode({ Version = "2012-10-17", Statement = concat([
    local.ecr_auth,
    { Effect = "Allow", Action = local.ecr_push, Resource = [local.ecr_runtime_repo, local.ecr_web_repo] },
    { Effect = "Allow", Action = ["ecr:GetRepositoryPolicy", "ecr:SetRepositoryPolicy"], Resource = [local.ecr_web_repo], Condition = local.via_cfn },
    { Effect = "Allow", Action = ["bedrock-agentcore:GetAgentRuntime", "bedrock-agentcore:UpdateAgentRuntime"], Resource = [local.chat_runtime] },
    { Effect = "Allow", Action = ["bedrock-agentcore:GetAgentRuntimeEndpoint", "bedrock-agentcore:InvokeAgentRuntime"], Resource = [local.chat_runtime, local.chat_endpoint] },
    { Effect = "Allow", Action = ["iam:PassRole"], Resource = concat([local.roles.runtime], var.graph_send_secret_arn == "" ? [] : [local.roles["chat-runtime"]]), Condition = { StringEquals = { "iam:PassedToService" = "bedrock-agentcore.amazonaws.com" } } },
    { Effect = "Allow", Action = ["s3:GetBucketVersioning"], Resource = [local.artifact] },
    { Effect = "Allow", Action = ["s3:GetObject", "s3:GetObjectVersion"], Resource = ["${local.artifact}/meetings-agent/chat/*.zip", "${local.artifact}/chat-web/*"] },
    { Effect = "Allow", Action = ["cloudformation:CreateChangeSet", "cloudformation:ExecuteChangeSet", "cloudformation:DescribeChangeSet", "cloudformation:DeleteChangeSet", "cloudformation:DescribeStacks", "cloudformation:DescribeStackEvents", "cloudformation:GetTemplateSummary"], Resource = [local.chat_stack] },
    { Effect = "Allow", Action = ["iam:CreateRole", "iam:PutRolePermissionsBoundary"], Resource = [local.chat_role], Condition = merge(local.via_cfn, { StringEquals = { "iam:PermissionsBoundary" = aws_iam_policy.chat_proxy_boundary[0].arn } }) },
    { Effect = "Allow", Action = ["iam:GetRole", "iam:GetRolePolicy", "iam:ListRolePolicies", "iam:ListAttachedRolePolicies", "iam:PutRolePolicy", "iam:DeleteRolePolicy", "iam:DeleteRole", "iam:TagRole", "iam:UntagRole"], Resource = [local.chat_role], Condition = local.via_cfn },
    { Effect = "Allow", Action = ["iam:PassRole"], Resource = [local.chat_role], Condition = merge(local.via_cfn, { StringEquals = { "iam:PassedToService" = "lambda.amazonaws.com" } }) },
    { Effect = "Allow", Action = ["lambda:CreateFunction", "lambda:UpdateFunctionCode", "lambda:UpdateFunctionConfiguration", "lambda:GetFunction", "lambda:GetFunctionConfiguration", "lambda:DeleteFunction", "lambda:CreateFunctionUrlConfig", "lambda:UpdateFunctionUrlConfig", "lambda:DeleteFunctionUrlConfig", "lambda:AddPermission", "lambda:RemovePermission", "lambda:GetPolicy", "lambda:ListTags", "lambda:TagResource", "lambda:UntagResource"], Resource = [local.chat_function, local.chat_image_function], Condition = local.via_cfn },
    { Effect = "Allow", Action = ["sqs:CreateQueue", "sqs:DeleteQueue", "sqs:GetQueueAttributes", "sqs:GetQueueUrl", "sqs:SetQueueAttributes", "sqs:TagQueue", "sqs:UntagQueue", "sqs:ListQueueTags"], Resource = [local.chat_mail_queue, "${local.chat_mail_queue}-failed"], Condition = local.via_cfn },
    { Effect = "Allow", Action = ["lambda:CreateEventSourceMapping", "lambda:UpdateEventSourceMapping", "lambda:DeleteEventSourceMapping"], Resource = ["*"], Condition = merge(local.via_cfn, { ArnEquals = { "lambda:FunctionArn" = [local.chat_function, local.chat_image_function] } }) },
    { Effect = "Allow", Action = ["lambda:GetEventSourceMapping"], Resource = ["arn:${local.partition}:lambda:${local.region}:${local.account}:event-source-mapping:*"], Condition = local.via_cfn },
    { Effect = "Allow", Action = ["lambda:GetFunctionUrlConfig"], Resource = [local.chat_function, local.chat_image_function] },
    { Effect = "Allow", Action = ["lambda:GetFunction"], Resource = [local.chat_image_function] },
    { Effect = "Allow", Action = ["secretsmanager:CreateSecret", "secretsmanager:UpdateSecret", "secretsmanager:DescribeSecret", "secretsmanager:DeleteSecret", "secretsmanager:TagResource", "secretsmanager:UntagResource"], Resource = [local.chat_secret, local.chat_session_secret], Condition = local.via_cfn },
    { Effect = "Allow", Action = ["secretsmanager:GetSecretValue"], Resource = [local.chat_secret] },
    { Effect = "Allow", Action = ["secretsmanager:GetRandomPassword", "logs:DescribeLogGroups"], Resource = ["*"], Condition = merge(local.via_cfn, { StringEquals = { "aws:RequestedRegion" = local.region } }) },
    { Effect = "Allow", Action = ["logs:CreateLogGroup", "logs:DeleteLogGroup", "logs:PutRetentionPolicy", "logs:DeleteRetentionPolicy", "logs:TagResource", "logs:UntagResource", "logs:ListTagsForResource"], Resource = [local.chat_log, "${local.chat_log}:*", local.chat_image_log, "${local.chat_image_log}:*"], Condition = local.via_cfn }
    ], var.chat_gateway_arn == "" ? [] : [
    { Effect = "Allow", Action = ["bedrock-agentcore:InvokeGateway"], Resource = [var.chat_gateway_arn] }
  ]) })
}
