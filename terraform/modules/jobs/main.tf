locals {
  functions = {
    ingest = {
      handler = "football_data_pipeline.handlers.ingest"
      timeout = 300
      memory  = 1024
    }
    transform = {
      handler = "football_data_pipeline.handlers.transform"
      timeout = 300
      memory  = 2048
    }
  }

  # Least privilege per job: ingest only writes its own prefixes, transform
  # reads staging and writes curated, neither can touch the other's output.
  write_prefixes = {
    ingest    = ["raw/*", "staging/*", "quarantine/*", "runs/ingest/*"]
    transform = ["curated/*", "runs/transform/*"]
  }
  read_prefixes = {
    # seed/ holds pre-uploaded pages for the simulated-data mode (html_prefix).
    ingest    = ["seed/*"]
    transform = ["staging/*", "curated/*"]
  }
}

data "aws_iam_policy_document" "lambda_assume" {
  statement {
    actions = ["sts:AssumeRole"]
    principals {
      type        = "Service"
      identifiers = ["lambda.amazonaws.com"]
    }
  }
}

resource "aws_iam_role" "job" {
  for_each = local.functions

  name               = "${var.project}-${each.key}"
  assume_role_policy = data.aws_iam_policy_document.lambda_assume.json
}

resource "aws_iam_role_policy_attachment" "job_logs" {
  for_each = local.functions

  role       = aws_iam_role.job[each.key].name
  policy_arn = "arn:aws:iam::aws:policy/service-role/AWSLambdaBasicExecutionRole"
}

resource "aws_iam_role_policy_attachment" "job_xray" {
  for_each = local.functions

  role       = aws_iam_role.job[each.key].name
  policy_arn = "arn:aws:iam::aws:policy/AWSXRayDaemonWriteAccess"
}

data "aws_iam_policy_document" "job_data" {
  for_each = local.functions

  statement {
    sid       = "WriteOwnPrefixes"
    actions   = ["s3:PutObject", "s3:AbortMultipartUpload"]
    resources = [for p in local.write_prefixes[each.key] : "${var.data_bucket_arn}/${p}"]
  }

  dynamic "statement" {
    for_each = length(local.read_prefixes[each.key]) > 0 ? [1] : []
    content {
      sid       = "ReadInputs"
      actions   = ["s3:GetObject"]
      resources = [for p in local.read_prefixes[each.key] : "${var.data_bucket_arn}/${p}"]
    }
  }

  dynamic "statement" {
    for_each = length(local.read_prefixes[each.key]) > 0 ? [1] : []
    content {
      sid       = "ListInputs"
      actions   = ["s3:ListBucket"]
      resources = [var.data_bucket_arn]
      condition {
        test     = "StringLike"
        variable = "s3:prefix"
        values   = local.read_prefixes[each.key]
      }
    }
  }
}

resource "aws_iam_role_policy" "job_data" {
  for_each = local.functions

  name   = "data-access"
  role   = aws_iam_role.job[each.key].id
  policy = data.aws_iam_policy_document.job_data[each.key].json
}

#trivy:ignore:AWS-0017 Logs contain run counts only; the default CloudWatch encryption is sufficient.
resource "aws_cloudwatch_log_group" "job" {
  for_each = local.functions

  name              = "/aws/lambda/${var.project}-${each.key}"
  retention_in_days = var.log_retention_days
}

resource "aws_lambda_function" "job" {
  for_each = local.functions

  function_name                  = "${var.project}-${each.key}"
  role                           = aws_iam_role.job[each.key].arn
  package_type                   = "Image"
  image_uri                      = var.image_uri
  architectures                  = ["arm64"]
  timeout                        = each.value.timeout
  memory_size                    = each.value.memory
  reserved_concurrent_executions = 1

  image_config {
    command = [each.value.handler]
  }

  environment {
    variables = {
      DATA_URL     = "s3://${var.data_bucket_name}"
      FIRST_SEASON = tostring(var.first_season)
      LAST_SEASON  = tostring(var.last_season)
    }
  }

  tracing_config {
    mode = "Active"
  }

  depends_on = [aws_cloudwatch_log_group.job, aws_iam_role_policy_attachment.job_logs]
}

# --- Orchestration: Step Functions runs ingest, then transform. ---

data "aws_iam_policy_document" "states_assume" {
  statement {
    actions = ["sts:AssumeRole"]
    principals {
      type        = "Service"
      identifiers = ["states.amazonaws.com"]
    }
  }
}

resource "aws_iam_role" "state_machine" {
  name               = "${var.project}-state-machine"
  assume_role_policy = data.aws_iam_policy_document.states_assume.json
}

data "aws_iam_policy_document" "state_machine" {
  statement {
    sid       = "InvokeJobs"
    actions   = ["lambda:InvokeFunction"]
    resources = [for f in aws_lambda_function.job : f.arn]
  }

  #trivy:ignore:AWS-0057 CloudWatch Logs delivery APIs for Step Functions do not support resource-level permissions.
  statement {
    sid = "DeliverLogs"
    actions = [
      "logs:CreateLogDelivery",
      "logs:GetLogDelivery",
      "logs:UpdateLogDelivery",
      "logs:DeleteLogDelivery",
      "logs:ListLogDeliveries",
      "logs:PutResourcePolicy",
      "logs:DescribeResourcePolicies",
      "logs:DescribeLogGroups",
    ]
    resources = ["*"]
  }

  #trivy:ignore:AWS-0057 X-Ray write APIs do not support resource-level permissions.
  statement {
    sid       = "Tracing"
    actions   = ["xray:PutTraceSegments", "xray:PutTelemetryRecords", "xray:GetSamplingRules", "xray:GetSamplingTargets"]
    resources = ["*"]
  }
}

resource "aws_iam_role_policy" "state_machine" {
  name   = "invoke-jobs"
  role   = aws_iam_role.state_machine.id
  policy = data.aws_iam_policy_document.state_machine.json
}

#trivy:ignore:AWS-0017 Execution history only; default encryption is sufficient.
resource "aws_cloudwatch_log_group" "state_machine" {
  name              = "/aws/vendedlogs/states/${var.project}"
  retention_in_days = var.log_retention_days
}

resource "aws_sfn_state_machine" "pipeline" {
  name     = var.project
  role_arn = aws_iam_role.state_machine.arn

  definition = jsonencode({
    Comment = "Weekly run: fetch and validate pages, then rebuild curated Parquet."
    StartAt = "Ingest"
    States = {
      Ingest = {
        Type       = "Task"
        Resource   = "arn:aws:states:::lambda:invoke"
        Parameters = { FunctionName = aws_lambda_function.job["ingest"].arn, "Payload.$" = "$" }
        ResultPath = "$.ingest"
        Retry = [{
          ErrorEquals     = ["Lambda.ServiceException", "Lambda.TooManyRequestsException", "States.Timeout"]
          IntervalSeconds = 30
          MaxAttempts     = 2
          BackoffRate     = 2
        }]
        Catch = [{ ErrorEquals = ["States.ALL"], Next = "Failed" }]
        Next  = "Transform"
      }
      Transform = {
        Type       = "Task"
        Resource   = "arn:aws:states:::lambda:invoke"
        Parameters = { FunctionName = aws_lambda_function.job["transform"].arn, Payload = {} }
        ResultPath = "$.transform"
        Retry = [{
          ErrorEquals     = ["Lambda.ServiceException", "Lambda.TooManyRequestsException"]
          IntervalSeconds = 10
          MaxAttempts     = 2
          BackoffRate     = 2
        }]
        Catch = [{ ErrorEquals = ["States.ALL"], Next = "Failed" }]
        End   = true
      }
      Failed = { Type = "Fail", Error = "PipelineFailed", Cause = "Ingest or transform failed; see the execution history." }
    }
  })

  logging_configuration {
    log_destination        = "${aws_cloudwatch_log_group.state_machine.arn}:*"
    include_execution_data = false
    level                  = "ERROR"
  }

  tracing_configuration {
    enabled = true
  }
}

# --- Schedule ---

data "aws_iam_policy_document" "scheduler_assume" {
  statement {
    actions = ["sts:AssumeRole"]
    principals {
      type        = "Service"
      identifiers = ["scheduler.amazonaws.com"]
    }
  }
}

resource "aws_iam_role" "scheduler" {
  name               = "${var.project}-scheduler"
  assume_role_policy = data.aws_iam_policy_document.scheduler_assume.json
}

resource "aws_iam_role_policy" "scheduler" {
  name = "start-pipeline"
  role = aws_iam_role.scheduler.id
  policy = jsonencode({
    Version = "2012-10-17"
    Statement = [{
      Effect   = "Allow"
      Action   = "states:StartExecution"
      Resource = aws_sfn_state_machine.pipeline.arn
    }]
  })
}

resource "aws_scheduler_schedule" "pipeline" {
  name                = var.project
  schedule_expression = var.schedule_expression

  flexible_time_window {
    mode = "OFF"
  }

  target {
    arn      = aws_sfn_state_machine.pipeline.arn
    role_arn = aws_iam_role.scheduler.arn
    input    = jsonencode({ first_season = var.first_season, last_season = var.last_season })
  }
}

# --- Alerting ---

#trivy:ignore:AWS-0136 The AWS-managed SNS key encrypts at rest; alarm messages carry no sensitive data.
resource "aws_sns_topic" "alarms" {
  name              = "${var.project}-alarms"
  kms_master_key_id = "alias/aws/sns"
}

resource "aws_sns_topic_subscription" "email" {
  count = var.alarm_email == "" ? 0 : 1

  topic_arn = aws_sns_topic.alarms.arn
  protocol  = "email"
  endpoint  = var.alarm_email
}

resource "aws_cloudwatch_metric_alarm" "pipeline_failed" {
  alarm_name          = "${var.project}-run-failed"
  alarm_description   = "A scheduled pipeline execution failed."
  namespace           = "AWS/States"
  metric_name         = "ExecutionsFailed"
  dimensions          = { StateMachineArn = aws_sfn_state_machine.pipeline.arn }
  statistic           = "Sum"
  period              = 3600
  evaluation_periods  = 1
  threshold           = 1
  comparison_operator = "GreaterThanOrEqualToThreshold"
  treat_missing_data  = "notBreaching"
  alarm_actions       = [aws_sns_topic.alarms.arn]
}
