data "oci_objectstorage_namespace" "current" {}

resource "oci_objectstorage_bucket" "terraform_state" {
  compartment_id = var.compartment_ocid
  namespace      = data.oci_objectstorage_namespace.current.namespace
  name           = var.state_bucket
  access_type    = "NoPublicAccess"
  storage_tier   = "Standard"
  versioning     = "Enabled"

  freeform_tags = {
    Project   = "devsu-devops"
    ManagedBy = "Terraform"
    Purpose   = "Terraform state and locking"
  }

  # Retention rules would prevent deletion of lock objects. Versioning enables
  # recovery without making the bucket or its objects publicly accessible.
  lifecycle {
    prevent_destroy = true
  }
}
