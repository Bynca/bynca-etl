terraform {
  required_version = ">= 1.6.0"

  # Stato su GCS, un bucket per progetto (#6). Bucket e prefisso per ambiente:
  # terraform init -backend-config=envs/<env>.gcs.tfbackend
  backend "gcs" {}

  required_providers {
    google = {
      source  = "hashicorp/google"
      version = "~> 6.0"
    }
  }
}

provider "google" {
  project = var.project_id
  region  = var.region
}
