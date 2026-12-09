resource "aws_iam_role" "runtime" {
  name                 = "${local.name}-runtime"
  permissions_boundary = local.boundary
  assume_role_policy = jsonencode({
    Version = "2012-10-17"
    Statement = [{
      Effect    = "Allow"
      Action    = "sts:AssumeRole"
      Principal = { Service = "bedrock-agentcore.amazonaws.com" }
      Condition = {
        StringEquals = { "aws:SourceAccount" = local.account }
        ArnLike      = { "aws:SourceArn" = "${local.runtime_arn_prefix}:*" }
      }
    }]
  })
}

locals {
  runtime_execution = {
    Version = "2012-10-17"
    Statement = concat([
      { Effect = "Allow", Action = ["ecr:GetAuthorizationToken"], Resource = "*" },
      { Effect = "Allow", Action = ["ecr:BatchGetImage", "ecr:GetDownloadUrlForLayer"], Resource = "arn:${local.partition}:ecr:${local.region}:${local.account}:repository/accor-meetings-runtime" },
      { Effect = "Allow", Action = ["logs:DescribeLogGroups"], Resource = "${local.logs}:*" },
      { Effect = "Allow", Action = ["logs:CreateLogGroup", "logs:DescribeLogStreams", "logs:PutResourcePolicy"], Resource = [local.agent_log, "${local.logs}:/aws/bedrock-agentcore/runtimes/${local.agent}_chat_image-*"] },
      { Effect = "Allow", Action = ["logs:CreateLogStream", "logs:PutLogEvents"], Resource = ["${local.agent_log}:log-stream:*", "${local.logs}:/aws/bedrock-agentcore/runtimes/${local.agent}_chat_image-*:log-stream:*"] },
      { Effect = "Allow", Action = ["xray:PutTraceSegments", "xray:PutTelemetryRecords", "xray:GetSamplingRules", "xray:GetSamplingTargets"], Resource = "*" },
      {
        Effect    = "Allow", Action = "cloudwatch:PutMetricData", Resource = "*"
        Condition = { StringEquals = { "cloudwatch:namespace" = "bedrock-agentcore" } }
      }
      ], local.runtime_telemetry_permissions, var.engine == "bedrock" ? [
      { Effect = "Allow", Action = "bedrock:InvokeModel", Resource = var.bedrock_model_arns }
      ] : [
      { Effect = "Allow", Action = "secretsmanager:GetSecretValue", Resource = [var.anthropic_secret_arn] }
    ])
  }
}

resource "aws_iam_role_policy" "runtime" {
  name   = "execution"
  role   = aws_iam_role.runtime.id
  policy = jsonencode(local.runtime_execution)
}

resource "aws_iam_role" "worker" {
  name                 = "${local.name}-worker"
  permissions_boundary = local.boundary
  assume_role_policy = jsonencode({
    Version = "2012-10-17"
    Statement = [{
      Effect = "Allow", Action = "sts:AssumeRole", Principal = { Service = "lambda.amazonaws.com" }
    }]
  })
}

resource "aws_iam_role_policy" "worker" {
  name = "execution"
  role = aws_iam_role.worker.id
  policy = jsonencode({
    Version = "2012-10-17"
    Statement = concat([
      { Effect = "Allow", Action = ["logs:CreateLogStream", "logs:PutLogEvents"], Resource = "${aws_cloudwatch_log_group.worker.arn}:*" },
      {
        Effect = "Allow", Action = "bedrock-agentcore:InvokeAgentRuntime",
        Resource = [
          aws_bedrockagentcore_agent_runtime.meetings_image.agent_runtime_arn,
          aws_bedrockagentcore_agent_runtime_endpoint.release_image["LIVE"].agent_runtime_endpoint_arn
        ]
      }
      ], var.graph_secret_arn != "" ? [
      { Effect = "Allow", Action = "secretsmanager:GetSecretValue", Resource = var.graph_secret_arn }
    ] : [])
  })
}

resource "aws_iam_role" "flow" {
  name                 = "${local.name}-flow"
  permissions_boundary = local.boundary
  assume_role_policy = jsonencode({
    Version = "2012-10-17"
    Statement = [{
      Effect = "Allow", Action = "sts:AssumeRole", Principal = { Service = "states.amazonaws.com" }
      Condition = {
        StringEqualsIfExists = { "aws:SourceAccount" = local.account }
        ArnLike = { "aws:SourceArn" = [
          "arn:${local.partition}:states:${local.region}:${local.account}:stateMachine:${local.name}",
          "arn:${local.partition}:states:${local.region}:${local.account}:stateMachine:${local.name}:*",
          "arn:${local.partition}:states:${local.region}:${local.account}:express:${local.name}:*",
          "arn:${local.partition}:states:${local.region}:${local.account}:execution:${local.name}:*",
        ] }
      }
    }]
  })
}

resource "aws_iam_role_policy" "flow" {
  name = "execution"
  role = aws_iam_role.flow.id
  policy = jsonencode({
    Version = "2012-10-17"
    Statement = [
      { Effect = "Allow", Action = "lambda:InvokeFunction", Resource = aws_lambda_function.worker.arn },
      # CloudWatch Logs delivery APIs for Express workflows require wildcard resources.
      { Effect = "Allow", Action = [
        "logs:CreateLogDelivery", "logs:GetLogDelivery", "logs:UpdateLogDelivery", "logs:DeleteLogDelivery",
        "logs:ListLogDeliveries", "logs:PutResourcePolicy", "logs:DescribeResourcePolicies", "logs:DescribeLogGroups"
      ], Resource = "*" }
    ]
  })
}
