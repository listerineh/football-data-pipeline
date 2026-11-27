# Same modules as the real deployment, pointed at the emulator.
module "storage" {
  source = "../../modules/storage"

  project = "football-data-pipeline"
}

module "jobs" {
  source = "../../modules/jobs"

  project             = "football-data-pipeline"
  image_uri           = "${module.storage.repository_url}:${var.image_tag}"
  data_bucket_name    = module.storage.data_bucket_name
  data_bucket_arn     = module.storage.data_bucket_arn
  first_season        = 2014
  last_season         = 2025
  schedule_expression = "cron(0 6 ? * MON *)"
  log_retention_days  = 1
  alarm_email         = ""
}

module "api" {
  source = "../../modules/api"

  project            = "football-data-pipeline"
  image_uri          = "${module.storage.repository_url}:${var.image_tag}"
  data_bucket_name   = module.storage.data_bucket_name
  data_bucket_arn    = module.storage.data_bucket_arn
  log_retention_days = 1
}
