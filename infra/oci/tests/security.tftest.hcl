# Native Terraform tests use mocked OCI data/resources and plan only.
# They never authenticate to OCI, launch an instance or create a remote lock.
mock_provider "oci" {
  mock_data "oci_identity_region_subscriptions" {
    defaults = {
      region_subscriptions = [{
        is_home_region = true
        region_key     = "IAD"
        region_name    = "us-ashburn-1"
        status         = "READY"
      }]
    }
  }

  mock_data "oci_identity_availability_domains" {
    defaults = {
      availability_domains = [{
        name = "TEST:US-ASHBURN-AD-1"
      }]
    }
  }

  mock_data "oci_core_images" {
    defaults = {
      images = [{
        id           = "ocid1.image.oc1.iad.mock-ubuntu-arm64"
        display_name = "Canonical-Ubuntu-24.04-aarch64-mock"
      }]
    }
  }
}

variables {
  tenancy_ocid     = "ocid1.tenancy.oc1..mock"
  compartment_ocid = "ocid1.compartment.oc1..mock"
  region           = "us-ashburn-1"
  ssh_public_key   = "ssh-ed25519 AAAAC3NzaC1lZDI1NTE5AAAAImock deployment-test"
}

run "free_size_and_restricted_network" {
  command = plan

  assert {
    condition = (
      oci_core_instance.k3s.shape == "VM.Standard.A1.Flex" &&
      oci_core_instance.k3s.shape_config[0].ocpus == 2 &&
      oci_core_instance.k3s.shape_config[0].memory_in_gbs == 8 &&
      tonumber(oci_core_instance.k3s.source_details[0].boot_volume_size_in_gbs) == 50 &&
      tonumber(oci_core_instance.k3s.source_details[0].boot_volume_vpus_per_gb) == 10
    )
    error_message = "La instancia debe permanecer dentro del tamaño A1 y boot volume acordados."
  }

  assert {
    condition = alltrue([
      for rule in oci_core_security_list.node.ingress_security_rules : (
        rule.protocol == "1" || (
          rule.protocol == "6" &&
          contains([22, 80, 443], try(rule.tcp_options[0].min, 0)) &&
          try(rule.tcp_options[0].min, -1) == try(rule.tcp_options[0].max, -2) &&
          (try(rule.tcp_options[0].min, 0) == 22 ? rule.source == var.ssh_allowed_cidr : rule.source == "0.0.0.0/0")
        )
      )
    ])
    error_message = "Solo SSH restringido, HTTP/HTTPS e ICMP pueden ingresar; API, PostgreSQL y NodePorts deben permanecer cerrados."
  }

  assert {
    condition     = length(oci_core_subnet.public.security_list_ids) == 1
    error_message = "La subnet debe usar únicamente la Security List dedicada."
  }

  assert {
    condition = (
      !output.public_ssh_enabled && output.ssh_command == null &&
      length([for rule in oci_core_security_list.node.ingress_security_rules : rule if rule.protocol == "6" && try(rule.tcp_options[0].min, 0) == 22]) == 0
    )
    error_message = "Sin un CIDR explícito no debe existir acceso SSH público."
  }

  assert {
    condition = (
      yamldecode(file("${path.module}/../../k8s/argocd/application.yaml")).spec.syncPolicy.automated.enabled == true &&
      yamldecode(file("${path.module}/../../k8s/argocd/application.yaml")).spec.destination.namespace != "argocd" &&
      contains([for rule in yamldecode(file("${path.module}/../../k8s/argocd/project.yaml")).spec.namespaceResourceBlacklist : rule.kind], "Secret")
    )
    error_message = "GitOps debe habilitar sync sin permitir que la aplicación gestione Secrets o el namespace administrativo."
  }

  assert {
    condition = (
      can(regex("secrets-encryption: true", base64decode(oci_core_instance.k3s.metadata["user_data"]))) &&
      can(regex("write-kubeconfig-mode: \"0600\"", base64decode(oci_core_instance.k3s.metadata["user_data"])))
    )
    error_message = "El bootstrap debe proteger Secrets en reposo y el kubeconfig administrativo."
  }
}

run "allow_memory_within_free_size" {
  command = plan
  variables {
    instance_memory_in_gbs = 12
  }
  assert {
    condition = (
      oci_core_instance.k3s.shape == "VM.Standard.A1.Flex" &&
      oci_core_instance.k3s.shape_config[0].ocpus == 2 &&
      oci_core_instance.k3s.shape_config[0].memory_in_gbs == 12
    )
    error_message = "Configurar 12 GB no debe cambiar la forma A1 ni las 2 OCPU."
  }
}

run "reject_memory_above_free_size" {
  command = plan
  variables {
    instance_memory_in_gbs = 16
  }
  expect_failures = [var.instance_memory_in_gbs]
}

run "reject_memory_below_supported_size" {
  command = plan
  variables {
    instance_memory_in_gbs = 4
  }
  expect_failures = [var.instance_memory_in_gbs]
}

run "reject_fractional_memory" {
  command = plan
  variables {
    instance_memory_in_gbs = 8.5
  }
  expect_failures = [var.instance_memory_in_gbs]
}

run "temporary_restricted_ssh" {
  command = plan
  variables {
    ssh_allowed_cidr = "201.183.52.61/32"
  }
  assert {
    condition = (
      output.public_ssh_enabled &&
      length([for rule in oci_core_security_list.node.ingress_security_rules : rule if rule.protocol == "6" && try(rule.tcp_options[0].min, 0) == 22 && rule.source == "201.183.52.61/32"]) == 1
    )
    error_message = "El acceso temporal solo debe habilitar la IP de administración autorizada."
  }
}

run "null_ssh_is_closed" {
  command = plan
  variables {
    ssh_allowed_cidr = null
  }
  assert {
    condition     = !output.public_ssh_enabled
    error_message = "Un CIDR null debe conservar SSH público cerrado."
  }
}

run "reject_public_ssh" {
  command = plan
  variables {
    ssh_allowed_cidr = "0.0.0.0/0"
  }
  expect_failures = [var.ssh_allowed_cidr]
}

run "reject_ipv6_ssh_cidr" {
  command = plan
  variables {
    ssh_allowed_cidr = "::/0"
  }
  expect_failures = [var.ssh_allowed_cidr]
}

run "reject_non_home_region" {
  command = plan
  variables {
    region = "us-phoenix-1"
  }
  expect_failures = [oci_core_instance.k3s]
}
