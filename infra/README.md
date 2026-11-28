# Infraestructura en OCI

Utilicé Terraform para preparar OCI. **El apply quedó parcial:** la VCN, subnet,
Internet Gateway, Route Table y Security List sí se crearon. Verifiqué con
`terraform state list` que quedaron registrados en el estado remoto
`infrastructure/terraform.tfstate`, dentro del bucket privado
`devsu-terraform-state` de Object Storage.

Las [evidencias de Terraform](../docs/Terraform-IAC-evidence/) muestran que la
instancia `VM.Standard.A1.Flex` falló con `Out of host capacity`: Oracle no tenía
capacidad disponible en Bogotá. La VM no se creó y K3s, ArgoCD y la aplicación
siguen pendientes de desplegarse en OCI. Los recursos de red y el estado remoto
se conservaron; no hace falta recrearlos para reintentar la instancia.

Capturas: [red creada](../docs/Terraform-IAC-evidence/recursocreadosIAC3.png) y
[error de capacidad](../docs/Terraform-IAC-evidence/Error%20falta%20de%20capacidad%20Bogota.png).

| Componente | Configuración |
| --- | --- |
| Terraform / provider OCI | `1.17.2` / `9.15.0` |
| Red | VCN, subnet pública, Internet Gateway, Route Table y Security List |
| Instancia | `VM.Standard.A1.Flex`, 2 OCPU, 8 GB RAM, Ubuntu 24.04 ARM64 |
| Disco | Boot volume de 50 GB; sin discos adicionales |
| Kubernetes / ArgoCD | K3s `v1.35.10+k3s1` / ArgoCD `v3.6.3`, sin HA |
| Backend | Object Storage privado, versionado y con locking nativo |

La memoria admite enteros entre 8 y 12 GB; OCI selecciona el Fault Domain.
El código exige la home region y no cambia a recursos de pago si falta capacidad.
Verificar las cuotas Always Free de toda la cuenta antes de aprobar recursos.

## Perfil local y validación

Desde la raíz del repositorio, usar el binario instalado y el perfil `devops`:

```bash
TF_BIN="$HOME/.local/share/devsu/terraform/1.17.2/terraform"
oci os ns get --profile devops --query data --raw-output
"$TF_BIN" fmt -check -recursive infra
```

Para validar sin crear recursos, usar una copia limpia del repositorio o CI:

```bash
for root in infra/bootstrap infra/oci; do
  "$TF_BIN" -chdir="$root" init -backend=false -input=false -lockfile=readonly
  "$TF_BIN" -chdir="$root" validate
  "$TF_BIN" -chdir="$root" test
done
bash infra/scripts/validate-gitops.sh
```

## Bootstrap del bucket

`infra/bootstrap` administra únicamente el bucket. **Ya existe en este entorno**;
estos comandos sirven para revisar su plan o preparar otra cuenta:

```bash
umask 077
cp -n infra/bootstrap/terraform.tfvars.example infra/bootstrap/terraform.tfvars
# Completar region, compartment_ocid y state_bucket; no agregar credenciales.
"$TF_BIN" -chdir=infra/bootstrap init -input=false -lockfile=readonly
"$TF_BIN" -chdir=infra/bootstrap plan -out=bootstrap.tfplan
"$TF_BIN" -chdir=infra/bootstrap show bootstrap.tfplan
```

Aplicar solo el plan autorizado. Si el bucket existe sin estar en el state,
inspeccionarlo e importarlo primero. Respaldar el state local fuera de Git.

## Backend remoto y nuevo plan

`infra/oci/backend.hcl` contiene solo bucket, namespace y región. En este entorno
son `devsu-terraform-state`, `ax9g91hau4cr` y `sa-bogota-1`. Las claves permanecen
en `~/.oci/config`; no introducirlas en tfvars ni en la configuración del backend.

```bash
# Solo en una configuración nueva: copiar los ejemplos y completar sus campos.
cp -n infra/oci/backend.hcl.example infra/oci/backend.hcl
cp -n infra/oci/terraform.tfvars.example infra/oci/terraform.tfvars
"$TF_BIN" -chdir=infra/oci init -input=false -lockfile=readonly -backend-config=backend.hcl
"$TF_BIN" -chdir=infra/oci state list
"$TF_BIN" -chdir=infra/oci plan -lock-timeout=5m -out=capacity-retry.tfplan
"$TF_BIN" -chdir=infra/oci show capacity-retry.tfplan
```

Tras el apply parcial, verificar la red en el state: el nuevo plan debe crear
solo la instancia. No recrear la red, reutilizar el plan fallido ni desactivar
el locking. El state usa `infrastructure/terraform.tfstate`; planes, tfvars y
backend.hcl quedan fuera de Git.

## GitHub Actions

El workflow `terraform.yml` valida PR y pushes a **master**. Plan y apply se
solicitan por separado en **Actions → Terraform → Run workflow**.

Configurar en el Environment `infrastructure`:

| Tipo | Nombres |
| --- | --- |
| Secrets | `OCI_TENANCY_OCID`, `OCI_USER_OCID`, `OCI_FINGERPRINT`, `OCI_PRIVATE_KEY`, `OCI_COMPARTMENT_OCID` |
| Variables obligatorias | `OCI_REGION`, `OCI_SSH_PUBLIC_KEY`, `TF_STATE_BUCKET`, `TF_STATE_NAMESPACE` |
| Variables opcionales | `OCI_INSTANCE_MEMORY_GBS` (default `8`), `OCI_SSH_ALLOWED_CIDR` (default vacío) |

1. Ejecutar `plan` y revisar el artefacto `plan.txt`.
2. Guardar el **Run ID y SHA-256** de esa ejecución.
3. Con autorización, solicitar `apply` con esos valores y la misma opción SSH.

El apply verifica repo, workflow, commit, hash y configuración del plan guardado,
que expira en un día. Si cambia el código o la configuración, generar otro plan.
Configurar Required reviewers cuando GitHub lo permita: el Environment por sí
solo no exige aprobación.

## Acceso y primer despliegue

SSH está cerrado (`ssh_allowed_cidr = ""`, `enable_public_ssh=false`). Limitar
cualquier apertura temporal a la IP del administrador, preferiblemente `/32`.
Se rechaza `0.0.0.0/0`. Solo HTTP/HTTPS permiten entrada pública; la API Kubernetes,
PostgreSQL y ArgoCD permanecen privados.

Cloud-init instalará K3s y ArgoCD sin activar la Application. Cuando exista la VM,
seguir [acceso y recuperación](ADMIN.md) y [Secrets y primer sync](SECRETS.md).
Reemplazar el dominio cloud de ejemplo. Actions publica el digest en Git;
ArgoCD lo lee desde el clúster, sin SSH desde los runners.

Respaldar datos y credenciales fuera de la única VM antes de reemplazarla.
No hay HA; cambiar Cloud-init tampoco repite el primer arranque.
