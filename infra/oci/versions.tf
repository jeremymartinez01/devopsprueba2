terraform {
  required_version = ">= 1.17.2, < 1.18.0"

  required_providers {
    oci = {
      source  = "oracle/oci"
      version = "~> 9.15.0"
    }
  }

  # Non-sensitive bucket/namespace/region are supplied with -backend-config.
  # Authentication is read from ~/.oci/config locally, or a temporary CI profile.
  backend "oci" {
    auth                = "APIKey"
    config_file_profile = "devops"
    key                 = "infrastructure/terraform.tfstate"
  }
}
