variable "floci_endpoint" {
  description = "Floci gateway URL. Must be a local address."
  type        = string
  default     = "http://localhost:4566"

  validation {
    condition     = can(regex("^http://(localhost|127\\.0\\.0\\.1|floci)(:[0-9]+)?$", var.floci_endpoint))
    error_message = "floci_endpoint must point at a local Floci instance, never at real AWS."
  }
}

variable "image_tag" {
  description = "Tag of the pipeline image built locally for Floci"
  type        = string
  default     = "floci"
}
