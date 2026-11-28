# Acceso administrativo

La VM sigue pendiente por falta de capacidad; este acceso aún no se ha probado.
Dejé SSH cerrado. La clave privada de deployment permanece en el Mac y es
distinta de la clave API OCI.

## Acceso temporal

1. Usar la IP pública actual del administrador con `/32`. Por ejemplo, en
   `terraform.tfvars`: `ssh_allowed_cidr = "201.183.52.61/32"`.
2. Generar y revisar un plan. Aplicarlo solo con autorización. En Actions,
   configurar `OCI_SSH_ALLOWED_CIDR` y marcar `enable_public_ssh=true` tanto en
   plan como en apply, conservando sus controles de Run ID y SHA-256.
3. Obtener `instance_public_ip` de los outputs y conectarse:

```bash
ssh -o IdentitiesOnly=yes -i /ruta/clave-deployment ubuntu@IP_PUBLICA
```

Dentro de la VM, comprobar la instalación:

```bash
sudo cloud-init status --wait
sudo k3s kubectl get nodes -o wide
sudo k3s kubectl -n argocd get pods,service
```

## Interfaz privada de ArgoCD

Dejar este comando abierto **en la VM**:

```bash
sudo k3s kubectl -n argocd port-forward --address=127.0.0.1 svc/argocd-server 8443:443
```

En otra terminal **del Mac**, abrir el túnel y entrar en `https://localhost:8443`:

```bash
ssh -o IdentitiesOnly=yes -i /ruta/clave-deployment -N \
  -L 127.0.0.1:8443:127.0.0.1:8443 ubuntu@IP_PUBLICA
```

Consultar la contraseña inicial desde la VM, sin guardarla en logs:

```bash
sudo k3s kubectl -n argocd get secret argocd-initial-admin-secret \
  -o jsonpath='{.data.password}' | base64 --decode
```

Cambiarla con `argocd login localhost:8443 --username admin --insecure` y
`argocd account update-password`, de forma interactiva. Luego eliminar el Secret
inicial. `--insecure` acepta el certificado autofirmado dentro del túnel.

Para Kubernetes desde el Mac, seguir [SECRETS.md](SECRETS.md). Al terminar,
cerrar túneles y retirar SSH con otro plan revisado (`ssh_allowed_cidr = ""` o
`enable_public_ssh=false`). ArgoCD seguirá consultando Git sin entrada pública.

## Recuperación sin SSH

Si cambió la IP, actualizar el CIDR con un plan aprobado. Si falla el arranque o
se pierde la clave, usar **OCI Console → instancia → Console connection →
Launch Cloud Shell connection**. Requiere permisos para la instancia, conexión
y reinicio; no abre puertos ni inicia una sesión Ubuntu automáticamente.

Reiniciar y entrar en GRUB: **Advanced options → recovery mode → root shell**.
Remontar con `mount -o remount,rw /` y reparar la configuración o
`/home/ubuntu/.ssh/authorized_keys` con una clave pública. Conservar propietario
`ubuntu:ubuntu`, `.ssh` con permisos `700` y archivo `600`. Reiniciar, verificar
el acceso y eliminar la Console Connection y cualquier regla SSH temporal.

Referencia: [OCI Console Connection](https://docs.oracle.com/en-us/iaas/Content/Compute/References/serialconsole.htm).
