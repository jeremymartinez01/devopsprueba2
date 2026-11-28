provider "oci" {
  auth                = "APIKey"
  config_file_profile = "devops"
  region              = var.region
}
