variable "alarm_email" {
  description = "Email for failure alarms; empty disables the subscription"
  type        = string
}

variable "data_bucket_arn" {
  description = "ARN of the data bucket"
  type        = string
}

variable "data_bucket_name" {
  description = "Name of the data bucket"
  type        = string
}

variable "first_season" {
  description = "First season to ingest"
  type        = number
}

variable "image_uri" {
  description = "Container image URI with an immutable tag"
  type        = string
}

variable "last_season" {
  description = "Last season to ingest"
  type        = number
}

variable "log_retention_days" {
  description = "CloudWatch Logs retention in days"
  type        = number
}

variable "project" {
  description = "Name prefix for every resource"
  type        = string
}

variable "schedule_expression" {
  description = "EventBridge Scheduler expression"
  type        = string
}
