output "function_names" {
  description = "Lambda function names by job"
  value       = { for k, f in aws_lambda_function.job : k => f.function_name }
}

output "state_machine_arn" {
  description = "ARN of the pipeline state machine"
  value       = aws_sfn_state_machine.pipeline.arn
}
