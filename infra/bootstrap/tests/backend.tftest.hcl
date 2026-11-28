mock_provider "oci" {
  mock_data "oci_objectstorage_namespace" {
    defaults = {
      namespace = "mocknamespace"
    }
  }
}

variables {
  region           = "us-ashburn-1"
  compartment_ocid = "ocid1.compartment.oc1..mock"
  state_bucket     = "devsu-mock-state"
}

run "private_versioned_state" {
  command = plan

  assert {
    condition = (
      oci_objectstorage_bucket.terraform_state.access_type == "NoPublicAccess" &&
      oci_objectstorage_bucket.terraform_state.versioning == "Enabled" &&
      oci_objectstorage_bucket.terraform_state.storage_tier == "Standard"
    )
    error_message = "El state debe mantenerse en un bucket privado Standard con versionado."
  }
}

run "reject_backend_incompatible_bucket_name" {
  command = plan
  variables {
    state_bucket = "invalid.bucket.name"
  }
  expect_failures = [var.state_bucket]
}
