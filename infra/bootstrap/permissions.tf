locals {
  state_key = "${aws_s3_bucket.state.arn}/meetings/application.tfstate"
  endpoints = [for name in ["DEFAULT", "STAGING", "LIVE"] : "${local.runtime}/runtime-endpoint/${name}"]
  pass_roles = [for name, service in {
    runtime = "bedrock-agentcore.amazonaws.com", chat-runtime = "bedrock-agentcore.amazonaws.com", worker = "lambda.amazonaws.com", flow = "states.amazonaws.com"
    } : {
    Effect    = "Allow", Action = ["iam:PassRole"], Resource = [local.roles[name]]
    Condition = { StringEquals = { "iam:PassedToService" = service } }
  } if contains(keys(local.roles), name)]
  endpoint_reads = {
    Effect   = "Allow", Action = ["bedrock-agentcore:GetAgentRuntimeEndpoint"]
    Resource = [local.runtime, "${local.runtime}/runtime-endpoint/STAGING", "${local.runtime}/runtime-endpoint/LIVE"]
  }
}

resource "aws_iam_role_policy" "infrastructure" {
  count = local.github ? 1 : 0
  name  = "manage-meetings-infrastructure"
  role  = aws_iam_role.github["infrastructure"].id
  policy = jsonencode({ Version = "2012-10-17", Statement = concat([
    local.ecr_auth,
    { Effect = "Allow", Action = local.ecr_push, Resource = [local.ecr_runtime_repo] },
    { Effect = "Allow", Action = ["s3:ListBucket"], Resource = [aws_s3_bucket.state.arn] },
    { Effect = "Allow", Action = ["s3:GetObject", "s3:PutObject"], Resource = [local.state_key, "${local.state_key}.tflock"] },
    { Effect = "Allow", Action = ["s3:DeleteObject"], Resource = ["${local.state_key}.tflock"] },
    { Effect = "Allow", Action = ["s3:CreateBucket", "s3:DeleteBucket", "s3:GetBucket*", "s3:ListBucket*", "s3:GetEncryptionConfiguration", "s3:GetLifecycleConfiguration", "s3:GetReplicationConfiguration", "s3:GetAccelerateConfiguration", "s3:GetObjectLockConfiguration", "s3:PutBucketVersioning", "s3:PutBucketPublicAccessBlock", "s3:PutBucketTagging", "s3:PutEncryptionConfiguration", "s3:PutBucketPolicy", "s3:DeleteBucketPolicy"], Resource = [local.artifact] },
    { Effect = "Allow", Action = ["s3:GetObject", "s3:GetObjectVersion"], Resource = ["${local.artifact}/meetings-agent/bootstrap.zip"] },
    { Effect = "Allow", Action = ["iam:CreateRole"], Resource = values(local.roles), Condition = { StringEquals = { "iam:PermissionsBoundary" = aws_iam_policy.boundary.arn } } },
    { Effect = "Allow", Action = ["iam:GetRole", "iam:GetRolePolicy", "iam:ListRolePolicies", "iam:ListInstanceProfilesForRole", "iam:ListAttachedRolePolicies", "iam:PutRolePolicy", "iam:DeleteRolePolicy", "iam:UpdateAssumeRolePolicy", "iam:UpdateRole", "iam:DeleteRole", "iam:TagRole", "iam:UntagRole"], Resource = values(local.roles) },
    { Effect = "Allow", Action = ["bedrock-agentcore:CreateAgentRuntime"], Resource = ["*"], Condition = { StringEquals = { "aws:RequestedRegion" = local.region, "aws:RequestTag/Project" = "accor-meetings" } } },
    { Effect = "Allow", Action = ["bedrock-agentcore:CreateWorkloadIdentity", "bedrock-agentcore:TagResource"], Resource = ["arn:${local.partition}:bedrock-agentcore:${local.region}:${local.account}:workload-identity-directory/default"] },
    { Effect = "Allow", Action = ["bedrock-agentcore:CreateWorkloadIdentity", "bedrock-agentcore:GetWorkloadIdentity", "bedrock-agentcore:DeleteWorkloadIdentity", "bedrock-agentcore:TagResource"], Resource = ["arn:${local.partition}:bedrock-agentcore:${local.region}:${local.account}:workload-identity-directory/default/workload-identity/accor_meetings_image-??????????", "arn:${local.partition}:bedrock-agentcore:${local.region}:${local.account}:workload-identity-directory/default/workload-identity/accor_meetings_chat_image-??????????"] },
    # CreateAgentRuntime authorizes the default endpoint before a runtime ID exists.
    { Effect = "Allow", Action = ["bedrock-agentcore:TagResource"], Resource = ["arn:${local.partition}:bedrock-agentcore:${local.region}:${local.account}:runtime/*"], Condition = { StringEquals = { "aws:RequestTag/Project" = "accor-meetings" } } },
    { Effect = "Allow", Action = ["bedrock-agentcore:CreateAgentRuntimeEndpoint"], Resource = ["arn:${local.partition}:bedrock-agentcore:${local.region}:${local.account}:runtime/*"] },
    { Effect = "Allow", Action = ["bedrock-agentcore:GetAgentRuntime", "bedrock-agentcore:GetAgentRuntimeEndpoint", "bedrock-agentcore:ListTagsForResource"], Resource = concat([local.legacy_runtime], [for name in ["STAGING", "LIVE"] : "${local.legacy_runtime}/runtime-endpoint/${name}"]) },
    { Effect = "Allow", Action = ["bedrock-agentcore:GetAgentRuntime", "bedrock-agentcore:GetAgentRuntimeEndpoint", "bedrock-agentcore:UpdateAgentRuntime", "bedrock-agentcore:UpdateAgentRuntimeEndpoint", "bedrock-agentcore:DeleteAgentRuntime", "bedrock-agentcore:DeleteAgentRuntimeEndpoint", "bedrock-agentcore:TagResource", "bedrock-agentcore:UntagResource", "bedrock-agentcore:ListTagsForResource"], Resource = concat([local.runtime, local.chat_runtime, local.chat_endpoint], local.endpoints) },
    { Effect = "Allow", Action = ["lambda:CreateFunction", "lambda:GetFunction", "lambda:GetFunctionConfiguration", "lambda:GetRuntimeManagementConfig", "lambda:GetFunctionCodeSigningConfig", "lambda:GetFunctionConcurrency", "lambda:GetPolicy", "lambda:UpdateFunctionCode", "lambda:UpdateFunctionConfiguration", "lambda:PutFunctionConcurrency", "lambda:DeleteFunctionConcurrency", "lambda:DeleteFunction", "lambda:ListVersionsByFunction", "lambda:ListTags", "lambda:TagResource", "lambda:UntagResource"], Resource = [local.lambda] },
    { Effect = "Allow", Action = ["states:CreateStateMachine", "states:DescribeStateMachine", "states:ListStateMachineVersions", "states:UpdateStateMachine", "states:DeleteStateMachine", "states:ListTagsForResource", "states:TagResource", "states:UntagResource", "states:StartSyncExecution"], Resource = [local.flow] },
    { Effect = "Allow", Action = ["cloudwatch:PutMetricAlarm", "cloudwatch:DeleteAlarms", "cloudwatch:DescribeAlarms", "cloudwatch:TagResource", "cloudwatch:UntagResource", "cloudwatch:ListTagsForResource"], Resource = ["arn:${local.partition}:cloudwatch:${local.region}:${local.account}:alarm:accor-meetings-*"] },
    { Effect = "Allow", Action = ["states:ValidateStateMachineDefinition", "logs:DescribeLogGroups"], Resource = ["*"], Condition = { StringEquals = { "aws:RequestedRegion" = local.region } } },
    { Effect = "Allow", Action = ["logs:CreateLogGroup", "logs:DeleteLogGroup", "logs:PutRetentionPolicy", "logs:DeleteRetentionPolicy", "logs:ListTagsForResource", "logs:TagResource", "logs:UntagResource"], Resource = concat(local.log_groups, [for group in local.log_groups : "${group}:*"]) }
    ], local.pass_roles, local.case_state_permissions, var.graph_send_secret_arn == "" ? [] : [
    { Effect = "Allow", Action = ["dynamodb:CreateTable", "dynamodb:DescribeTable", "dynamodb:UpdateTable", "dynamodb:DescribeContinuousBackups", "dynamodb:DescribeTimeToLive", "dynamodb:ListTagsOfResource", "dynamodb:TagResource", "dynamodb:UntagResource"], Resource = [local.chat_ledger] }
  ]) })
}

resource "aws_iam_role_policy" "staging" {
  count = local.github ? 1 : 0
  role  = aws_iam_role.github["staging"].id
  name  = "evaluate-and-stage"
  policy = jsonencode({ Version = "2012-10-17", Statement = concat([
    local.ecr_auth,
    { Effect = "Allow", Action = local.ecr_push, Resource = [local.ecr_runtime_repo] },
    local.endpoint_reads,
    { Effect = "Allow", Action = ["bedrock-agentcore:GetAgentRuntime", "bedrock-agentcore:UpdateAgentRuntime"], Resource = [local.runtime] },
    { Effect = "Allow", Action = ["bedrock-agentcore:UpdateAgentRuntimeEndpoint", "bedrock-agentcore:InvokeAgentRuntime"], Resource = [local.runtime, "${local.runtime}/runtime-endpoint/STAGING"] },
    { Effect = "Allow", Action = ["iam:PassRole"], Resource = [local.roles.runtime], Condition = { StringEquals = { "iam:PassedToService" = "bedrock-agentcore.amazonaws.com" } } },
    { Effect = "Allow", Action = ["s3:GetBucketVersioning"], Resource = [local.artifact] },
    { Effect = "Allow", Action = ["s3:GetObject", "s3:GetObjectVersion"], Resource = ["${local.artifact}/meetings-agent/*/*.zip"] }
  ], local.model, local.anthropic) })
}
resource "aws_iam_role_policy" "production" {
  count = local.github ? 1 : 0
  role  = aws_iam_role.github["production"].id
  name  = "promote-tested-runtime"
  policy = jsonencode({ Version = "2012-10-17", Statement = [
    local.endpoint_reads,
    { Effect = "Allow", Action = ["bedrock-agentcore:UpdateAgentRuntimeEndpoint", "bedrock-agentcore:InvokeAgentRuntime"], Resource = [local.runtime, "${local.runtime}/runtime-endpoint/LIVE"] },
    { Effect = "Allow", Action = ["states:StartSyncExecution"], Resource = [local.flow] }
  ] })
}
