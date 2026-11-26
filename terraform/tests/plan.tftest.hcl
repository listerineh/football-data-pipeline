# Plan-only tests with a mocked AWS provider: no credentials, no resources.
mock_provider "aws" {
  mock_data "aws_caller_identity" {
    defaults = { account_id = "123456789012" }
  }
  mock_data "aws_iam_policy_document" {
    defaults = { json = "{\"Version\":\"2012-10-17\",\"Statement\":[]}" }
  }
}

variables {
  image_tag = "abc1234"
}

run "bucket_name_includes_account_id" {
  command = plan

  assert {
    condition     = module.storage.data_bucket_name == "football-data-pipeline-data-123456789012"
    error_message = "bucket name must include the account id"
  }
}

run "latest_tag_is_rejected" {
  command = plan

  variables {
    image_tag = "latest"
  }

  expect_failures = [var.image_tag]
}

run "bad_project_name_is_rejected" {
  command = plan

  variables {
    project = "Football Data"
  }

  expect_failures = [var.project]
}
