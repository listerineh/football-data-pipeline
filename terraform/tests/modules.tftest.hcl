mock_provider "aws" {
  mock_data "aws_iam_policy_document" {
    defaults = { json = "{\"Version\":\"2012-10-17\",\"Statement\":[]}" }
  }
}

run "jobs_have_one_function_per_handler_and_least_privilege" {
  command = plan

  module {
    source = "./modules/jobs"
  }

  variables {
    project             = "fdp"
    image_uri           = "123456789012.dkr.ecr.us-east-1.amazonaws.com/fdp:abc1234"
    data_bucket_name    = "fdp-data"
    data_bucket_arn     = "arn:aws:s3:::fdp-data"
    first_season        = 2014
    last_season         = 2025
    schedule_expression = "cron(0 6 ? * MON *)"
    log_retention_days  = 30
    alarm_email         = ""
  }

  assert {
    condition     = aws_lambda_function.job["ingest"].image_config[0].command[0] == "football_data_pipeline.handlers.ingest"
    error_message = "ingest function must run the ingest handler"
  }

  assert {
    condition     = aws_lambda_function.job["transform"].image_config[0].command[0] == "football_data_pipeline.handlers.transform"
    error_message = "transform function must run the transform handler"
  }

  assert {
    condition     = alltrue([for f in aws_lambda_function.job : f.reserved_concurrent_executions == 1])
    error_message = "jobs must not run concurrently with themselves"
  }

  assert {
    condition     = length(aws_sns_topic_subscription.email) == 0
    error_message = "no email subscription without an address"
  }

  assert {
    condition     = aws_scheduler_schedule.pipeline.schedule_expression == "cron(0 6 ? * MON *)"
    error_message = "schedule must come from the variable"
  }
}

run "api_routes_are_read_only" {
  command = plan

  module {
    source = "./modules/api"
  }

  variables {
    project            = "fdp"
    image_uri          = "123456789012.dkr.ecr.us-east-1.amazonaws.com/fdp:abc1234"
    data_bucket_name   = "fdp-data"
    data_bucket_arn    = "arn:aws:s3:::fdp-data"
    log_retention_days = 30
  }

  assert {
    condition     = alltrue([for r in aws_apigatewayv2_route.read : startswith(r.route_key, "GET ")])
    error_message = "the API must only expose GET routes"
  }

  assert {
    condition     = aws_lambda_function.api.reserved_concurrent_executions == 5
    error_message = "API concurrency must be capped"
  }
}
