resource "aws_cloudwatch_log_group" "worker" {
  name              = "/aws/lambda/${local.name}-worker"
  retention_in_days = 14
}

resource "aws_lambda_function" "worker" {
  function_name    = "${local.name}-worker"
  role             = aws_iam_role.worker.arn
  filename         = "${path.module}/../dist/worker.zip"
  source_code_hash = filebase64sha256("${path.module}/../dist/worker.zip")
  runtime          = "python3.13"
  architectures    = ["arm64"]
  handler          = "worker.handler"
  memory_size      = 256
  timeout          = 90

  environment {
    variables = merge({
      RUNTIME_ARN = aws_bedrockagentcore_agent_runtime.meetings_image.agent_runtime_arn
    }, var.graph_secret_arn == "" ? {} : { GRAPH_SECRET = var.graph_secret_arn })
  }
  depends_on = [aws_iam_role_policy.worker]
}

resource "aws_cloudwatch_log_group" "flow" {
  name              = "/aws/vendedlogs/states/${local.name}"
  retention_in_days = 14
}

resource "aws_sfn_state_machine" "meetings" {
  name     = local.name
  type     = "EXPRESS"
  role_arn = aws_iam_role.flow.arn
  logging_configuration {
    log_destination        = "${aws_cloudwatch_log_group.flow.arn}:*"
    include_execution_data = false
    level                  = "ERROR"
  }
  definition = jsonencode({
    StartAt        = "Source"
    TimeoutSeconds = 150
    States = merge({
      Source = {
        Type = "Choice"
        Choices = [
          { Variable = "$.message_id", IsPresent = true, Next = var.graph_secret_arn == "" ? "GraphUnavailable" : "ReadGraph" },
          { And = [{ Variable = "$.message", IsPresent = true }, { Variable = "$.message", IsString = true }], Next = "Qualify" }
        ]
        Default = "InvalidInput"
      }
      InvalidInput = { Type = "Fail", Error = "InvalidInput", Cause = "Provide a text message or Graph message_id." }
      Qualify = {
        Type       = "Task", Resource = "arn:${local.partition}:states:::lambda:invoke",
        OutputPath = "$.Payload",
        Parameters = { FunctionName = aws_lambda_function.worker.arn, Payload = { action = "qualify", "input.$" = "$" } }, End = true
      }
      }, var.graph_secret_arn == "" ? { GraphUnavailable = {
        Type = "Fail", Error = "GraphUnavailable", Cause = "The Graph mailbox has not been configured."
        } } : {}, var.graph_secret_arn != "" ? { ReadGraph = {
        Type       = "Task", Resource = "arn:${local.partition}:states:::lambda:invoke",
        OutputPath = "$.Payload",
        Parameters = { FunctionName = aws_lambda_function.worker.arn, Payload = { action = "read", "input.$" = "$" } }, Next = "Qualify"
    } } : {})
  })
  depends_on = [aws_iam_role_policy.flow]
}
