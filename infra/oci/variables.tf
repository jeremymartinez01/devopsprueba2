variable "tenancy_ocid" {
  description = "OCID de la tenancy; se usa para consultar AD y home region."
  type        = string
  sensitive   = true
}

variable "compartment_ocid" {
  description = "Compartment dedicado existente; Terraform no crea compartments."
  type        = string
  sensitive   = true
}

variable "region" {
  description = "Home region de la tenancy, necesaria para Always Free."
  type        = string

  validation {
    condition     = length(trimspace(var.region)) > 0
    error_message = "region no puede estar vacía."
  }
}

variable "instance_memory_in_gbs" {
  description = "Memoria de la única instancia A1, entre 8 y 12 GB dentro del tamaño acordado; inicialmente 8 GB para probar disponibilidad."
  type        = number
  default     = 8
  nullable    = false

  validation {
    condition = (
      var.instance_memory_in_gbs >= 8 &&
      var.instance_memory_in_gbs <= 12 &&
      floor(var.instance_memory_in_gbs) == var.instance_memory_in_gbs
    )
    error_message = "instance_memory_in_gbs debe ser un número entero entre 8 y 12; no se amplía la cuota Always Free automáticamente."
  }
}

variable "ssh_public_key" {
  description = "Clave SSH pública de administración en una sola línea; siempre se instala para permitir acceso privado o recuperación. Nunca usar la privada."
  type        = string

  validation {
    condition     = can(regex("^(ssh-ed25519|ssh-rsa|ecdsa-sha2-nistp[0-9]+) [A-Za-z0-9+/=]+( [^\\r\\n]*)?$", trimspace(var.ssh_public_key)))
    error_message = "Proporcionar una clave SSH pública OpenSSH válida en una sola línea."
  }
}

variable "ssh_allowed_cidr" {
  description = "CIDR IPv4 opcional para SSH público; vacío deshabilita la regla. Preferir una IP /32 para acceso temporal."
  type        = string
  default     = ""
  nullable    = false

  validation {
    condition = trimspace(var.ssh_allowed_cidr) == "" || (
      can(cidrnetmask(trimspace(var.ssh_allowed_cidr))) && try(
        tonumber(split("/", trimspace(var.ssh_allowed_cidr))[1]) >= 24 &&
        tonumber(split("/", trimspace(var.ssh_allowed_cidr))[1]) <= 32,
        false,
      )
    )
    error_message = "Usar vacío para cerrar SSH o un CIDR IPv4 restringido /24 a /32; no se permite 0.0.0.0/0."
  }
}

variable "availability_domain" {
  description = "AD opcional. Por defecto, el primer AD de la región; cambiar si no hay capacidad A1."
  type        = string
  default     = null
  nullable    = true

  validation {
    condition     = var.availability_domain == null ? true : length(trimspace(var.availability_domain)) > 0
    error_message = "availability_domain debe ser null o un nombre de AD no vacío."
  }
}

variable "image_ocid" {
  description = "Imagen Ubuntu 24.04 ARM64 opcional fijada por OCID; null consulta la imagen compatible más reciente."
  type        = string
  default     = null
  nullable    = true

  validation {
    condition     = var.image_ocid == null ? true : startswith(var.image_ocid, "ocid1.image.")
    error_message = "image_ocid debe ser null o un OCID de imagen OCI."
  }
}

variable "name_prefix" {
  description = "Prefijo corto para los nombres de recursos."
  type        = string
  default     = "devsu"

  validation {
    condition     = can(regex("^[a-z][a-z0-9-]{1,20}$", var.name_prefix))
    error_message = "name_prefix debe usar 2 a 21 caracteres: minúsculas, números o guiones."
  }
}
