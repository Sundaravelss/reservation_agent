# Administrator provisions repositories before the first image build or deployment.
resource "aws_ecr_repository" "images" {
  for_each             = toset(["accor-meetings-runtime", "accor-meetings-chat-web"])
  name                 = each.key
  image_tag_mutability = "IMMUTABLE"
  image_scanning_configuration {
    scan_on_push = true
  }
  lifecycle {
    prevent_destroy = true
  }
}

resource "aws_ecr_repository_policy" "web_lambda" {
  repository = aws_ecr_repository.images["accor-meetings-chat-web"].name
  policy = jsonencode({ Version = "2012-10-17", Statement = [{
    Sid       = "LambdaECRImageRetrievalPolicy"
    Effect    = "Allow"
    Principal = { Service = "lambda.amazonaws.com" }
    Action    = ["ecr:BatchGetImage", "ecr:GetDownloadUrlForLayer"]
    Condition = { ArnLike = { "aws:SourceArn" = "arn:${local.partition}:lambda:${local.region}:${local.account}:function:accor-meetings-chat-web-image" } }
  }] })
}

locals {
  ecr_runtime_repo = "arn:${local.partition}:ecr:${local.region}:${local.account}:repository/accor-meetings-runtime"
  ecr_web_repo     = "arn:${local.partition}:ecr:${local.region}:${local.account}:repository/accor-meetings-chat-web"
  ecr_auth         = { Effect = "Allow", Action = ["ecr:GetAuthorizationToken"], Resource = ["*"] }
  ecr_pull         = ["ecr:BatchGetImage", "ecr:GetDownloadUrlForLayer"]
  ecr_push         = concat(local.ecr_pull, ["ecr:BatchCheckLayerAvailability", "ecr:CompleteLayerUpload", "ecr:DescribeImages", "ecr:InitiateLayerUpload", "ecr:PutImage", "ecr:UploadLayerPart"])
}

output "image_repositories" {
  value = { for name, repository in aws_ecr_repository.images : name => repository.repository_url }
}
