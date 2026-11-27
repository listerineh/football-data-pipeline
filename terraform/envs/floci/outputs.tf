output "api_id" {
  description = "HTTP API id, used to build the Floci invoke host"
  value       = module.api.api_id
}

output "data_bucket_name" {
  description = "Data bucket inside Floci"
  value       = module.storage.data_bucket_name
}

output "repository_url" {
  description = "ECR repository inside Floci; the image is built and pushed under this exact URI"
  value       = module.storage.repository_url
}

output "state_machine_arn" {
  description = "Pipeline state machine inside Floci"
  value       = module.jobs.state_machine_arn
}
