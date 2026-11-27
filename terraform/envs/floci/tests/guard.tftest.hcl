# The emulator root must never be pointed at real AWS.
mock_provider "aws" {
  mock_data "aws_caller_identity" {
    defaults = { account_id = "000000000000" }
  }
  mock_data "aws_iam_policy_document" {
    defaults = { json = "{\"Version\":\"2012-10-17\",\"Statement\":[]}" }
  }
}

run "local_endpoint_is_accepted" {
  command = plan
}

run "real_aws_endpoint_is_rejected" {
  command = plan

  variables {
    floci_endpoint = "https://s3.us-east-1.amazonaws.com"
  }

  expect_failures = [var.floci_endpoint]
}
