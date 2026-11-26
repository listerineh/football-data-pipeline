variable "alarm_email" {
  description = "Email subscribed to pipeline failure alarms. Leave empty to create the topic without a subscription."
  type        = string
  default     = ""
}

variable "first_season" {
  description = "First season the ingest job fetches"
  type        = number
  default     = 2014
}

variable "image_tag" {
  description = "Tag of the container image in ECR used by every Lambda function"
  type        = string

  validation {
    condition     = can(regex("^[A-Za-z0-9_.-]{1,128}$", var.image_tag)) && var.image_tag != "latest"
    error_message = "image_tag must be an immutable tag (for example a git SHA), not \"latest\"."
  }
}

variable "last_season" {
  description = "Last season the ingest job fetches"
  type        = number
  default     = 2025
}

variable "log_retention_days" {
  description = "Retention for Lambda, Step Functions and API access logs"
  type        = number
  default     = 30
}

variable "project" {
  description = "Name prefix for every resource"
  type        = string
  default     = "football-data-pipeline"

  validation {
    condition     = can(regex("^[a-z0-9-]{3,40}$", var.project))
    error_message = "project must be 3-40 lowercase letters, digits or hyphens."
  }
}

variable "region" {
  description = "AWS region"
  type        = string
  default     = "us-east-1"
}

variable "schedule_expression" {
  description = "EventBridge Scheduler expression for the pipeline run"
  type        = string
  default     = "cron(0 6 ? * MON *)"
}
