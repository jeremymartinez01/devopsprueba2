variable "region" {
  description = "Región OCI para el bucket del backend; utilizar la home region."
  type        = string
}

variable "compartment_ocid" {
  description = "OCID del Compartment dedicado existente."
  type        = string
  sensitive   = true
}

variable "state_bucket" {
  description = "Nombre del bucket privado, único dentro del namespace."
  type        = string

  validation {
    condition     = can(regex("^[A-Za-z0-9_-]{1,256}$", var.state_bucket))
    error_message = "El backend OCI requiere un nombre de bucket con letras, números, guiones o guiones bajos; sin puntos."
  }
}
