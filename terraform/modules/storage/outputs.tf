output "data_bucket_arn" {
  description = "ARN of the data bucket"
  value       = aws_s3_bucket.data.arn
}

output "data_bucket_name" {
  description = "Name of the data bucket"
  value       = aws_s3_bucket.data.bucket
}

output "repository_url" {
  description = "URL of the ECR repository"
  value       = aws_ecr_repository.pipeline.repository_url
}
