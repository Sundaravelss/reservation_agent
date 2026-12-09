output "runtime_id" {
  value = aws_bedrockagentcore_agent_runtime.meetings.agent_runtime_id
}

output "runtime_arn" {
  value = aws_bedrockagentcore_agent_runtime.meetings.agent_runtime_arn
}

output "runtime_role_arn" {
  value = aws_iam_role.runtime.arn
}

output "artifact_bucket" {
  value = aws_s3_bucket.artifacts.id
}

output "flow_arn" {
  value = aws_sfn_state_machine.meetings.arn
}

output "worker_name" {
  value = aws_lambda_function.worker.function_name
}
