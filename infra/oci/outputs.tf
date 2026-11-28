output "instance_public_ip" {
  description = "IP pública efímera; puede cambiar si la instancia se reemplaza."
  value       = oci_core_instance.k3s.public_ip
}

output "instance_private_ip" {
  description = "IP privada del único nodo K3s."
  value       = oci_core_instance.k3s.private_ip
}

output "ssh_command" {
  description = "Solo disponible si se habilita SSH público explícitamente; completar la ruta de la clave privada local."
  value       = trimspace(var.ssh_allowed_cidr) == "" ? null : "ssh -o IdentitiesOnly=yes -i /ruta/clave-deployment ubuntu@${oci_core_instance.k3s.public_ip}"
}

output "kubernetes_ssh_tunnel_command" {
  description = "Túnel administrativo opcional; requiere habilitar SSH público y no abre TCP 6443 en OCI."
  value       = trimspace(var.ssh_allowed_cidr) == "" ? null : "ssh -o IdentitiesOnly=yes -i /ruta/clave-deployment -N -L 127.0.0.1:6443:127.0.0.1:6443 ubuntu@${oci_core_instance.k3s.public_ip}"
}

output "k3s_version" {
  description = "Versión fijada por cloud-init para el primer arranque."
  value       = local.k3s_version
}

output "public_ssh_enabled" {
  description = "Indica si se habilitó una regla SSH pública; false por defecto."
  value       = trimspace(var.ssh_allowed_cidr) != ""
}

output "argocd_version" {
  description = "Versión no-HA fijada para el bootstrap; UI accesible solo mediante acceso administrativo."
  value       = local.argocd_version
}
