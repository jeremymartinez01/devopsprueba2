# Acceso administrativo y recuperación

Este procedimiento se utiliza **después de un apply de infraestructura
autorizado**. No se ha ejecutado contra una VM en esta entrega. La configuración
predeterminada mantiene SSH público cerrado, al igual que PostgreSQL, la API de
Kubernetes y la interfaz de ArgoCD.

## Estado predeterminado

`ssh_allowed_cidr = ""` no crea una regla de entrada TCP 22. Un `null` explícito
utiliza también ese valor predeterminado. La Variable de GitHub
`OCI_SSH_ALLOWED_CIDR` puede omitirse o quedar vacía. El workflow añade
`enable_public_ssh=false` por defecto: incluso si la Variable conserva el valor
anterior `201.183.52.61/32`, no lo utiliza hasta activar esa opción explícitamente.
No dejar un CIDR activo en un `.tfvars` local salvo durante un acceso
administrativo autorizado.

`ssh_public_key` continúa siendo obligatoria: preconfigura la clave pública del
administrador durante el primer arranque. La clave privada permanece en el
equipo del operador. No se definen contraseñas del sistema en Cloud-init ni en
Terraform. Mantener el acceso a la cuenta OCI y sus mecanismos de recuperación
independiente de esa clave SSH.

## Abrir acceso temporal restringido

La administración inicial puede hacerse abriendo SSH temporalmente desde una
única IP pública. En `infra/oci/terraform.tfvars`, cambiar únicamente:

```hcl
ssh_allowed_cidr = "201.183.52.61/32"
```

Utilizar la IP pública actual si ha cambiado. `0.0.0.0/0` se rechaza por
validación. El operador que use Actions debe modificar la Variable
`OCI_SSH_ALLOWED_CIDR` de `infrastructure`, marcar `enable_public_ssh=true` tanto
al generar el plan como al solicitar su apply, y seguir el procedimiento de plan
revisado y apply autorizado. No se añaden rangos de runners GitHub.

Desde la raíz del repositorio, con el backend ya inicializado:

```bash
terraform -chdir=infra/oci plan -lock-timeout=5m -out=admin-access.tfplan
terraform -chdir=infra/oci show admin-access.tfplan
```

Comprobar que el cambio esperado sea la regla SSH restringida. Solo después de
aprobar ese plan, ejecutarlo:

```bash
terraform -chdir=infra/oci apply admin-access.tfplan
```

Obtener la IP pública de `terraform output` y conectarse con la clave de
deployment existente:

```bash
ssh -o IdentitiesOnly=yes -i /ruta/clave-deployment ubuntu@IP_PUBLICA
```

La clave SSH de deployment es distinta de la clave API del perfil OCI `devops`.
La apertura temporal se realiza mediante la API de OCI; no requiere acceso SSH
previo a la VM. Así se puede actualizar el CIDR si cambia la IP del operador.

## Administrar K3s y acceder a ArgoCD

Dentro de la sesión SSH:

```bash
sudo cloud-init status --wait
sudo systemctl status k3s --no-pager
sudo k3s kubectl get nodes -o wide
sudo k3s kubectl -n argocd get pods,service
```

Para ArgoCD, dejar este port-forward ejecutándose **dentro de la VM**:

```bash
sudo k3s kubectl -n argocd port-forward --address=127.0.0.1 svc/argocd-server 8443:443
```

En otra terminal del Mac, establecer el túnel hacia ese puerto local de la VM:

```bash
ssh -o IdentitiesOnly=yes -i /ruta/clave-deployment -N \
  -L 127.0.0.1:8443:127.0.0.1:8443 ubuntu@IP_PUBLICA
```

Abrir `https://localhost:8443`. El certificado inicial de ArgoCD es autofirmado;
este endpoint solo está accesible por los dos reenvíos locales. No crear un
Ingress, NodePort o LoadBalancer para la interfaz administrativa.

La contraseña inicial se genera **en Kubernetes durante la instalación**.
Después de completar Cloud-init, un administrador puede consultarla manualmente
desde otra sesión SSH a la VM:

```bash
sudo k3s kubectl -n argocd get secret argocd-initial-admin-secret \
  -o jsonpath='{.data.password}' | base64 --decode
```

No copiar la salida a Git, archivos del backend, Terraform outputs, scripts de
bootstrap ni logs de Actions. Con la CLI de ArgoCD de la misma versión que el
servidor, iniciar sesión desde el Mac y cambiar la contraseña de forma
interactiva, sin pasarla como argumento del proceso:

```bash
argocd login localhost:8443 --username admin --insecure
argocd account update-password
```

`--insecure` acepta el certificado autofirmado del endpoint local, manteniendo
HTTPS dentro del túnel. Guardar la nueva contraseña fuera del repositorio en un
gestor de contraseñas. Tras verificar el cambio, eliminar el Secret inicial
desde la VM:

```bash
sudo k3s kubectl -n argocd delete secret argocd-initial-admin-secret
```

El bootstrap no consulta ni imprime esa contraseña. Las credenciales generadas
por ArgoCD permanecen en el clúster y no forman parte de Terraform state.

### Kubectl remoto opcional

La opción más sencilla es ejecutar `sudo k3s kubectl` por SSH. Si se necesita
`kubectl` local, abrir otro túnel con un puerto distinto al usado por ArgoCD:

```bash
ssh -o IdentitiesOnly=yes -i /ruta/clave-deployment -N \
  -L 127.0.0.1:16443:127.0.0.1:6443 ubuntu@IP_PUBLICA
```

Copiar `/etc/rancher/k3s/k3s.yaml` mediante la sesión SSH a un archivo privado
fuera del repositorio, con permisos `600`. En **esa copia**, cambiar únicamente
el endpoint del servidor a `https://127.0.0.1:16443`. Usar un `KUBECONFIG`
explícito por comando para conservar el contexto local K3d:

```bash
KUBECONFIG="$HOME/.config/devsu/kubeconfig-cloud" kubectl get nodes
```

El kubeconfig contiene credenciales administrativas reales: no almacenarlo en
Git, Cloud-init, Terraform, artefactos ni la configuración local de K3d. La API
6443 permanece sin entrada pública en OCI.

## Cerrar el acceso temporal

Al terminar, cerrar los port-forwards y sesiones SSH. Restaurar en el `.tfvars`:

```hcl
ssh_allowed_cidr = ""
```

Si se utilizó Actions, generar otro plan y solicitar su apply con
`enable_public_ssh=false`; la Variable puede vaciarse o conservarse para una
futura apertura explícita. Revisar que el plan retire la regla SSH:

```bash
terraform -chdir=infra/oci plan -lock-timeout=5m -out=close-admin-access.tfplan
terraform -chdir=infra/oci show close-admin-access.tfplan
```

Solo tras aprobar el cierre:

```bash
terraform -chdir=infra/oci apply close-admin-access.tfplan
```

Cerrar SSH no interrumpe el modelo pull de ArgoCD: este consulta Git mediante
conexiones salientes. El futuro CD no necesita una conexión SSH desde los
runners. Una conexión administrativa privada, por ejemplo Tailscale, podrá
evaluarse por separado; no se aprovisionan credenciales de esa red ahora.

## Recuperación mediante OCI Console Connection

Si el problema es únicamente la IP administrativa, actualizar el CIDR mediante
el plano de control OCI y un nuevo plan autorizado. Si se pierde la clave SSH,
falla `sshd` o hay un problema de arranque, utilizar la consola de recuperación.

La identidad del operador necesita permisos IAM para leer la instancia y
gestionar `instance-console-connection`, además del permiso correspondiente para
reiniciar cuando haga falta. Limitar esos permisos al Compartment del proyecto;
no crear políticas ni credenciales de recuperación desde Cloud-init. Oracle
documenta las operaciones en su guía de Console Connection.

1. Entrar en OCI Console con la identidad autorizada y abrir la instancia.
2. En **Console connection**, elegir **Launch Cloud Shell connection**. La
   integración crea una conexión y una clave SSH temporal; el acceso a los
   servidores de consola OCI utiliza TCP 443. No requiere abrir 22 o 6443 en la
   VM. Cloud Shell es gratuito dentro de sus límites mensuales.
3. Observar el arranque y los mensajes de error. **La autenticación de la
   conexión OCI no inicia una sesión de Ubuntu automáticamente.** La imagen no
   tiene una contraseña de usuario preconfigurada para ese login.
4. Si hace falta reparar el sistema sin una sesión existente, coordinar un
   reinicio. Cloud-init deja el menú GRUB visible durante diez segundos para
   facilitar la recuperación. En UEFI, usar `Esc` para acceder al menú si es
   necesario; elegir **Advanced options for Ubuntu**, el kernel en **recovery
   mode** y la opción de shell de root.
5. Desde el shell de recuperación, remontar la raíz en escritura con
   `mount -o remount,rw /`. Reparar el archivo de configuración afectado o
   restaurar una clave **pública** válida en
   `/home/ubuntu/.ssh/authorized_keys`, con propietario `ubuntu:ubuntu`,
   directorio `.ssh` con permisos `700` y archivo con permisos `600`. No pegar
   claves privadas ni crear una contraseña reutilizada para el bootstrap.
6. Reiniciar normalmente y verificar el acceso mediante una apertura SSH `/32`
   temporal aprobada. Mantener actualizada también `ssh_public_key` para futuros
   aprovisionamientos.
7. Cerrar la sesión y **eliminar la Console Connection** al finalizar; volver a
   retirar cualquier regla SSH temporal.

Este procedimiento de Ubuntu se basa en sus opciones de recuperación; no se ha
probado todavía sobre la VM del proyecto. No asumir que cambiar
`metadata.ssh_authorized_keys` o Cloud-init en una instancia existente reejecute
el primer arranque o repare su `authorized_keys`. La reparación de una instancia
ya creada debe realizarse dentro del sistema, por acceso existente o recuperación.
OCI Run Command no se utiliza como mecanismo de recuperación de esta imagen
Ubuntu, que no figura entre sus imágenes soportadas.

## Referencias

- [OCI Console Connection y permisos IAM](https://docs.oracle.com/en-us/iaas/Content/Compute/References/serialconsole.htm).
- [Cloud Shell y límites de uso gratuito](https://docs.oracle.com/en-us/iaas/Content/API/Concepts/cloudshellintro.htm).
- [Canonical: entrar en recovery mode](https://ubuntu.com/docs/authd/stable-docs/howto/enter-recovery-mode/).
- [Ubuntu: recovery mode y filesystem](https://wiki.ubuntu.com/RecoveryMode).
- [Imágenes soportadas por OCI Run Command](https://docs.oracle.com/en-us/iaas/Content/Compute/Tasks/runningcommands.htm).
- [ArgoCD: acceso privado y contraseña inicial](https://argo-cd.readthedocs.io/en/stable/getting_started/).
