module "storage" {
  source = "./modules/storage"

  project = var.project
}

module "jobs" {
  source = "./modules/jobs"

  project             = var.project
  image_uri           = "${module.storage.repository_url}:${var.image_tag}"
  data_bucket_name    = module.storage.data_bucket_name
  data_bucket_arn     = module.storage.data_bucket_arn
  first_season        = var.first_season
  last_season         = var.last_season
  schedule_expression = var.schedule_expression
  log_retention_days  = var.log_retention_days
  alarm_email         = var.alarm_email
}

module "api" {
  source = "./modules/api"

  project            = var.project
  image_uri          = "${module.storage.repository_url}:${var.image_tag}"
  data_bucket_name   = module.storage.data_bucket_name
  data_bucket_arn    = module.storage.data_bucket_arn
  log_retention_days = var.log_retention_days
}
