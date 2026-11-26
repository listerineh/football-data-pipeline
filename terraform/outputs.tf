output "api_url" {
  description = "Base URL of the query API"
  value       = module.api.api_url
}

output "data_bucket_name" {
  description = "S3 bucket holding raw, staging, quarantine and curated data"
  value       = module.storage.data_bucket_name
}

output "repository_url" {
  description = "ECR repository to push the pipeline image to"
  value       = module.storage.repository_url
}

output "state_machine_arn" {
  description = "Step Functions state machine that runs ingest then transform"
  value       = module.jobs.state_machine_arn
}
