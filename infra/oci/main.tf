locals {
  shape          = "VM.Standard.A1.Flex"
  k3s_version    = "v1.35.10+k3s1"
  argocd_release = jsondecode(file("${path.module}/argocd/release.json"))
  argocd_version = local.argocd_release.version
  # Verify the pinned upstream manifest before applying any installation objects.
  argocd_manifest_sha256 = local.argocd_release.manifest_sha256
  home_regions           = [for region in data.oci_identity_region_subscriptions.current.region_subscriptions : region.region_name if region.is_home_region]
  selected_ad            = var.availability_domain != null ? var.availability_domain : data.oci_identity_availability_domains.current.availability_domains[0].name
  selected_image         = var.image_ocid != null ? var.image_ocid : try(data.oci_core_images.ubuntu_arm64[0].images[0].id, "")
  tags = {
    Project   = "devsu-devops"
    ManagedBy = "Terraform"
  }
}

data "oci_identity_region_subscriptions" "current" {
  tenancy_id = var.tenancy_ocid
}

data "oci_identity_availability_domains" "current" {
  compartment_id = var.tenancy_ocid
}

data "oci_core_images" "ubuntu_arm64" {
  count = var.image_ocid == null ? 1 : 0

  compartment_id           = var.compartment_ocid
  operating_system         = "Canonical Ubuntu"
  operating_system_version = "24.04"
  shape                    = local.shape
  state                    = "AVAILABLE"
  sort_by                  = "TIMECREATED"
  sort_order               = "DESC"
}

resource "oci_core_vcn" "this" {
  compartment_id = var.compartment_ocid
  display_name   = "${var.name_prefix}-vcn"
  cidr_blocks    = ["10.0.0.0/16"]
  dns_label      = "devsu"
  freeform_tags  = local.tags
}

resource "oci_core_internet_gateway" "this" {
  compartment_id = var.compartment_ocid
  vcn_id         = oci_core_vcn.this.id
  display_name   = "${var.name_prefix}-internet-gateway"
  enabled        = true
  freeform_tags  = local.tags
}

resource "oci_core_route_table" "public" {
  compartment_id = var.compartment_ocid
  vcn_id         = oci_core_vcn.this.id
  display_name   = "${var.name_prefix}-public-routes"
  freeform_tags  = local.tags

  route_rules {
    destination       = "0.0.0.0/0"
    destination_type  = "CIDR_BLOCK"
    network_entity_id = oci_core_internet_gateway.this.id
  }
}

resource "oci_core_security_list" "node" {
  compartment_id = var.compartment_ocid
  vcn_id         = oci_core_vcn.this.id
  display_name   = "${var.name_prefix}-node-security"
  freeform_tags  = local.tags

  dynamic "ingress_security_rules" {
    for_each = trimspace(var.ssh_allowed_cidr) == "" ? [] : [trimspace(var.ssh_allowed_cidr)]

    content {
      description = "SSH opcional desde el CIDR de administración autorizado"
      protocol    = "6"
      source      = ingress_security_rules.value
      source_type = "CIDR_BLOCK"
      stateless   = false

      tcp_options {
        min = 22
        max = 22
      }
    }
  }

  dynamic "ingress_security_rules" {
    for_each = toset([80, 443])

    content {
      description = "Traefik: tráfico web público"
      protocol    = "6"
      source      = "0.0.0.0/0"
      source_type = "CIDR_BLOCK"
      stateless   = false

      tcp_options {
        min = ingress_security_rules.value
        max = ingress_security_rules.value
      }
    }
  }

  ingress_security_rules {
    description = "ICMP fragmentation needed para Path MTU Discovery"
    protocol    = "1"
    source      = "0.0.0.0/0"
    source_type = "CIDR_BLOCK"
    stateless   = false

    icmp_options {
      type = 3
      code = 4
    }
  }

  # No ingress rules for PostgreSQL, Kubernetes API, kubelet or NodePorts.
  egress_security_rules {
    description      = "Descarga de paquetes, imágenes y conexiones salientes"
    destination      = "0.0.0.0/0"
    destination_type = "CIDR_BLOCK"
    protocol         = "all"
    stateless        = false
  }
}

resource "oci_core_subnet" "public" {
  compartment_id             = var.compartment_ocid
  vcn_id                     = oci_core_vcn.this.id
  display_name               = "${var.name_prefix}-public-subnet"
  cidr_block                 = "10.0.1.0/24"
  dns_label                  = "public"
  route_table_id             = oci_core_route_table.public.id
  security_list_ids          = [oci_core_security_list.node.id]
  prohibit_public_ip_on_vnic = false
  freeform_tags              = local.tags
}

resource "oci_core_instance" "k3s" {
  compartment_id      = var.compartment_ocid
  availability_domain = local.selected_ad
  # fault_domain is intentionally omitted so OCI can select it automatically.
  display_name  = "${var.name_prefix}-k3s"
  shape         = local.shape
  freeform_tags = local.tags

  # Avoid retaining orphan boot volumes that consume the shared free quota.
  # An intentional destroy/replacement also deletes the local cluster's data.
  preserve_boot_volume = false

  shape_config {
    ocpus         = 2
    memory_in_gbs = var.instance_memory_in_gbs
  }

  source_details {
    source_type             = "image"
    source_id               = local.selected_image
    boot_volume_size_in_gbs = 50
    boot_volume_vpus_per_gb = 10
  }

  create_vnic_details {
    subnet_id        = oci_core_subnet.public.id
    assign_public_ip = true
    hostname_label   = "k3s"
    display_name     = "${var.name_prefix}-k3s-vnic"
  }

  instance_options {
    are_legacy_imds_endpoints_disabled = true
  }

  metadata = {
    ssh_authorized_keys = trimspace(var.ssh_public_key)
    user_data = base64encode(templatefile("${path.module}/cloud-init.yaml.tftpl", {
      k3s_version            = local.k3s_version
      argocd_version         = local.argocd_version
      argocd_manifest_sha256 = local.argocd_manifest_sha256
      argocd_kustomization   = file("${path.module}/argocd/kustomization.yaml")
      argocd_project         = file("${path.module}/../../k8s/argocd/project.yaml")
      argocd_application     = file("${path.module}/../../k8s/argocd/application.yaml")
    }))
  }

  lifecycle {
    # OCI refreshes the platform-image catalog. Do not replace the cluster just
    # because a newer image was published; upgrades/replacements are explicit.
    ignore_changes = [source_details[0].source_id]

    precondition {
      condition     = contains(local.home_regions, var.region)
      error_message = "Always Free exige desplegar en la home region de la tenancy."
    }

    precondition {
      condition     = local.selected_image != ""
      error_message = "No se encontró una imagen Ubuntu 24.04 compatible con A1; proporcionar image_ocid ARM64 válido."
    }
  }
}
