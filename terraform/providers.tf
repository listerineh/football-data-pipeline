provider "aws" {
  region = var.region

  default_tags {
    tags = {
      Project   = var.project
      ManagedBy = "Terraform"
      Repo      = "github.com/listerineh/football-data-pipeline"
    }
  }
}
