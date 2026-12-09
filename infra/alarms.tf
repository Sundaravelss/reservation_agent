# Existing qualification path. Outlook FIFO/Pipes alarms belong to the deferred
# queue migration. No alarm action/notification destination is assumed.
locals {
  demo_alarms = {
    express-failures = {
      namespace = "AWS/States", metric = "ExecutionsFailed", dimensions = { StateMachineArn = aws_sfn_state_machine.meetings.arn }
    }
    express-timeouts = {
      namespace = "AWS/States", metric = "ExecutionsTimedOut", dimensions = { StateMachineArn = aws_sfn_state_machine.meetings.arn }
    }
    worker-errors = {
      namespace = "AWS/Lambda", metric = "Errors", dimensions = { FunctionName = aws_lambda_function.worker.function_name }
    }
    worker-throttles = {
      namespace = "AWS/Lambda", metric = "Throttles", dimensions = { FunctionName = aws_lambda_function.worker.function_name }
    }
  }
}

resource "aws_cloudwatch_metric_alarm" "demo" {
  for_each            = local.demo_alarms
  alarm_name          = "${local.name}-${each.key}"
  alarm_description   = "Inspect the corresponding workflow or Lambda logs for synthetic demo failures."
  namespace           = each.value.namespace
  metric_name         = each.value.metric
  dimensions          = each.value.dimensions
  statistic           = "Sum"
  period              = 60
  evaluation_periods  = 1
  threshold           = 0
  comparison_operator = "GreaterThanThreshold"
  treat_missing_data  = "notBreaching"
}
