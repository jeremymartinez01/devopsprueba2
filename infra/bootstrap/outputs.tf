output "backend_config" {
  description = "Configuración no sensible para inicializar el stack OCI."
  value = {
    bucket    = oci_objectstorage_bucket.terraform_state.name
    namespace = data.oci_objectstorage_namespace.current.namespace
    region    = var.region
  }
}

output "namespace" {
  value = data.oci_objectstorage_namespace.current.namespace
}

output "bucket" {
  value = oci_objectstorage_bucket.terraform_state.name
}
