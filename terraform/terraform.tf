terraform {
  required_version = ">= 1.10"

  required_providers {
    aws = {
      source  = "hashicorp/aws"
      version = "~> 6.74"
    }
  }

  # Partial configuration: pass bucket, key and region with -backend-config.
  # use_lockfile gives native S3 state locking (no DynamoDB table).
  backend "s3" {
    use_lockfile = true
    encrypt      = true
  }
}
