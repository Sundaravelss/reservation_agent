output "runtime_id" {
  value = aws_bedrockagentcore_agent_runtime.meetings_image.agent_runtime_id
}

output "runtime_arn" {
  value = aws_bedrockagentcore_agent_runtime.meetings_image.agent_runtime_arn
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

output "chat_runtime_id" {
  value = try(aws_bedrockagentcore_agent_runtime.chat[0].agent_runtime_id, null)
}

output "chat_runtime_arn" {
  value = try(aws_bedrockagentcore_agent_runtime.chat[0].agent_runtime_arn, null)
}
