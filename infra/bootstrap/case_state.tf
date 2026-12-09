locals {
  case_state_table = "arn:${local.partition}:dynamodb:${local.region}:${local.account}:table/accor-meetings-case-state"
  case_state_boundary = [
    { Effect = "Allow", Action = ["dynamodb:GetItem", "dynamodb:UpdateItem"], Resource = [local.case_state_table],
    Condition = { ArnEquals = { "aws:PrincipalArn" = [for name, arn in local.roles : arn if contains(["runtime", "chat-runtime"], name)] } } }
  ]
  case_state_permissions = [
    { Effect = "Allow", Action = ["dynamodb:CreateTable", "dynamodb:DescribeTable", "dynamodb:UpdateTable", "dynamodb:DescribeContinuousBackups", "dynamodb:DescribeTimeToLive", "dynamodb:ListTagsOfResource", "dynamodb:TagResource", "dynamodb:UntagResource"], Resource = [local.case_state_table] }
  ]
}
