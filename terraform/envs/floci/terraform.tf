# Local emulation only. This root has no remote backend and its provider can
# only reach Floci on localhost; it never talks to a real AWS account.
terraform {
  required_version = ">= 1.10"

  required_providers {
    aws = {
      source  = "hashicorp/aws"
      version = "~> 6.74"
    }
  }
}
