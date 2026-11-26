variable "data_bucket_arn" {
  description = "ARN of the data bucket"
  type        = string
}

variable "data_bucket_name" {
  description = "Name of the data bucket"
  type        = string
}

variable "image_uri" {
  description = "Container image URI with an immutable tag"
  type        = string
}

variable "log_retention_days" {
  description = "CloudWatch Logs retention in days"
  type        = number
}

variable "project" {
  description = "Name prefix for every resource"
  type        = string
}
