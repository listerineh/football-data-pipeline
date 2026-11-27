provider "aws" {
  region     = "us-east-1"
  access_key = "test"
  secret_key = "test"

  skip_credentials_validation = true
  skip_metadata_api_check     = true
  skip_requesting_account_id  = true
  skip_region_validation      = true
  s3_use_path_style           = true

  # Every service the modules use must be listed: an unlisted service would
  # fall back to the real AWS endpoint (and fail, since the keys are fake).
  endpoints {
    apigatewayv2 = var.floci_endpoint
    cloudwatch   = var.floci_endpoint
    ecr          = var.floci_endpoint
    iam          = var.floci_endpoint
    lambda       = var.floci_endpoint
    logs         = var.floci_endpoint
    s3           = var.floci_endpoint
    scheduler    = var.floci_endpoint
    sfn          = var.floci_endpoint
    sns          = var.floci_endpoint
    sts          = var.floci_endpoint
  }

  default_tags {
    tags = {
      Project   = "football-data-pipeline"
      ManagedBy = "Terraform"
      Target    = "floci-emulator"
    }
  }
}
