locals {
  chat_ledger   = "arn:${local.partition}:dynamodb:${local.region}:${local.account}:table/accor-meetings-chat-delivery"
  chat_name     = "accor-meetings-chat-web"
  chat_stack    = "arn:${local.partition}:cloudformation:${local.region}:${local.account}:stack/${local.chat_name}/*"
  chat_runtime  = "arn:${local.partition}:bedrock-agentcore:${local.region}:${local.account}:runtime/accor_meetings_chat-??????????"
  chat_endpoint = "${local.chat_runtime}/runtime-endpoint/DEFAULT"
  chat_function = "arn:${local.partition}:lambda:${local.region}:${local.account}:function:${local.chat_name}"
  chat_role     = "arn:${local.partition}:iam::${local.account}:role/${local.chat_name}-Role-*"
  chat_secret   = "arn:${local.partition}:secretsmanager:${local.region}:${local.account}:secret:/accor/meetings/chat-web/basic-auth-??????"
  chat_log      = "${local.logs}:/aws/lambda/${local.chat_name}"
  via_cfn       = { "ForAnyValue:StringEquals" = { "aws:CalledVia" = "cloudformation.amazonaws.com" } }
}

resource "aws_iam_policy" "chat_proxy_boundary" {
  count = local.github ? 1 : 0
  name  = "accor-meetings-chat-proxy-boundary"
  policy = jsonencode({ Version = "2012-10-17", Statement = [
    { Effect = "Allow", Action = ["bedrock-agentcore:InvokeAgentRuntime"], Resource = [local.chat_runtime, local.chat_endpoint] },
    { Effect = "Allow", Action = ["secretsmanager:GetSecretValue"], Resource = [local.chat_secret] },
    { Effect = "Allow", Action = ["logs:CreateLogStream", "logs:PutLogEvents"], Resource = ["${local.chat_log}:*"] }
  ] })
}

resource "aws_iam_role_policy" "chat" {
  count = local.github ? 1 : 0
  role  = aws_iam_role.github["chat"].id
  name  = "release-hosted-chat"
  policy = jsonencode({ Version = "2012-10-17", Statement = [
    { Effect = "Allow", Action = ["bedrock-agentcore:GetAgentRuntime", "bedrock-agentcore:UpdateAgentRuntime"], Resource = [local.chat_runtime] },
    { Effect = "Allow", Action = ["bedrock-agentcore:GetAgentRuntimeEndpoint", "bedrock-agentcore:InvokeAgentRuntime"], Resource = [local.chat_runtime, local.chat_endpoint] },
    { Effect = "Allow", Action = ["iam:PassRole"], Resource = concat([local.roles.runtime], var.graph_send_secret_arn == "" ? [] : [local.roles["chat-runtime"]]), Condition = { StringEquals = { "iam:PassedToService" = "bedrock-agentcore.amazonaws.com" } } },
    { Effect = "Allow", Action = ["s3:GetBucketVersioning"], Resource = [local.artifact] },
    { Effect = "Allow", Action = ["s3:PutObject", "s3:GetObject", "s3:GetObjectVersion", "s3:AbortMultipartUpload"], Resource = ["${local.artifact}/meetings-agent/chat/*.zip", "${local.artifact}/chat-web/*"] },
    { Effect = "Allow", Action = ["cloudformation:CreateChangeSet", "cloudformation:ExecuteChangeSet", "cloudformation:DescribeChangeSet", "cloudformation:DeleteChangeSet", "cloudformation:DescribeStacks", "cloudformation:DescribeStackEvents"], Resource = [local.chat_stack] },
    { Effect = "Allow", Action = ["iam:CreateRole", "iam:PutRolePermissionsBoundary"], Resource = [local.chat_role], Condition = merge(local.via_cfn, { StringEquals = { "iam:PermissionsBoundary" = aws_iam_policy.chat_proxy_boundary[0].arn } }) },
    { Effect = "Allow", Action = ["iam:GetRole", "iam:GetRolePolicy", "iam:ListRolePolicies", "iam:ListAttachedRolePolicies", "iam:PutRolePolicy", "iam:DeleteRolePolicy", "iam:DeleteRole", "iam:TagRole", "iam:UntagRole"], Resource = [local.chat_role], Condition = local.via_cfn },
    { Effect = "Allow", Action = ["iam:PassRole"], Resource = [local.chat_role], Condition = merge(local.via_cfn, { StringEquals = { "iam:PassedToService" = "lambda.amazonaws.com" } }) },
    { Effect = "Allow", Action = ["lambda:CreateFunction", "lambda:UpdateFunctionCode", "lambda:UpdateFunctionConfiguration", "lambda:GetFunction", "lambda:GetFunctionConfiguration", "lambda:DeleteFunction", "lambda:CreateFunctionUrlConfig", "lambda:UpdateFunctionUrlConfig", "lambda:DeleteFunctionUrlConfig", "lambda:AddPermission", "lambda:RemovePermission", "lambda:GetPolicy", "lambda:ListTags", "lambda:TagResource", "lambda:UntagResource"], Resource = [local.chat_function], Condition = local.via_cfn },
    { Effect = "Allow", Action = ["lambda:GetFunctionUrlConfig"], Resource = [local.chat_function] },
    { Effect = "Allow", Action = ["secretsmanager:CreateSecret", "secretsmanager:UpdateSecret", "secretsmanager:DescribeSecret", "secretsmanager:DeleteSecret", "secretsmanager:TagResource", "secretsmanager:UntagResource"], Resource = [local.chat_secret], Condition = local.via_cfn },
    { Effect = "Allow", Action = ["secretsmanager:GetSecretValue"], Resource = [local.chat_secret] },
    { Effect = "Allow", Action = ["secretsmanager:GetRandomPassword", "logs:DescribeLogGroups"], Resource = ["*"], Condition = merge(local.via_cfn, { StringEquals = { "aws:RequestedRegion" = local.region } }) },
    { Effect = "Allow", Action = ["logs:CreateLogGroup", "logs:DeleteLogGroup", "logs:PutRetentionPolicy", "logs:DeleteRetentionPolicy", "logs:TagResource", "logs:UntagResource", "logs:ListTagsForResource"], Resource = [local.chat_log, "${local.chat_log}:*"], Condition = local.via_cfn }
  ] })
}
