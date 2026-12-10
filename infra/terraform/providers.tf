terraform {
  required_version = "~> 1.17.0" # la CI usa 1.17.3 (.github/actions/terraform)

  # Stato su GCS, un bucket per progetto (#6). Bucket e prefisso per ambiente:
  # terraform init -backend-config=envs/<env>.gcs.tfbackend
  backend "gcs" {}

  required_providers {
    google = {
      source  = "hashicorp/google"
      version = "~> 8.12"
    }
  }
}

provider "google" {
  project = var.project_id
  region  = var.region
}
