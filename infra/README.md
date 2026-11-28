# OCI, K3s y ArgoCD con Terraform

Esta fase prepara la infraestructura y el bootstrap GitOps. **No se ha ejecutado
Terraform apply ni creado recursos en OCI.** Cloud-init instalará K3s y ArgoCD
cuando se apruebe y ejecute el aprovisionamiento. Docker, CI y Kubernetes local
se conservan. El flujo CD está descrito en [docs/CD.md](../docs/CD.md). Actions publica el digest
en Git y ArgoCD sincroniza con hooks y smoke tests; no hay acceso SSH desde CI/CD.

## Estructura

```text
infra/bootstrap/                  Bucket privado y versionado del state
infra/oci/                        VCN, subnet, gateway, rutas, Security List, A1
infra/oci/cloud-init.yaml.tftpl    Instalación inicial K3s y ArgoCD
infra/oci/argocd/                  Release/checksum y ajustes no-HA
infra/scripts/                    Autenticación temporal y validación GitOps
infra/ADMIN.md                    Acceso temporal, túneles y recuperación
infra/SECRETS.md                  Aprovisionamiento inicial fuera de Terraform
k8s/argocd/                       AppProject y Application GitOps con hooks
k8s/overlays/cloud/               Overlay preparado; no aplicado
k8s/overlays/cloud/migrations/    Job reutilizado como hook Sync de ArgoCD
.github/workflows/terraform.yml   Validación, plan y apply autorizado
```

## Infraestructura y versiones

| Componente | Configuración |
| --- | --- |
| Terraform / provider OCI | `1.17.2` / `9.15.0`, con lockfiles macOS ARM64 y Linux AMD64. |
| VCN / subnet regional pública | `10.0.0.0/16` / `10.0.1.0/24`. |
| Internet Gateway / Route Table | Salida `0.0.0.0/0` al gateway. |
| Security List | TCP 80/443 público; ICMP tipo 3/código 4; SSH cerrado por defecto. |
| Compute | Una ARM64 `VM.Standard.A1.Flex`, 2 OCPU y 8 GB RAM inicialmente (configurable hasta 12). |
| Boot | 50 GB, Balanced 10 VPU/GB; sin discos adicionales. |
| Sistema operativo | Ubuntu 24.04 compatible con A1; `image_ocid` opcional. |
| K3s | `v1.35.10+k3s1`, containerd, Traefik, metrics-server y local-path. |
| ArgoCD | `v3.6.3`, instalación oficial **no-HA**, una réplica por componente. |
| Backend | OCI Object Storage Standard privado, versionado y state locking nativo. |

ArgoCD 3.6 está probado con Kubernetes 1.35. Las imágenes fijadas de ArgoCD, Dex
`v2.46.0` y Redis `8.10.1-alpine` incluyen `linux/arm64`. El manifiesto oficial se
descarga usando su versión y se verifica con SHA-256 antes de aplicarlo; versión
y checksum residen en `infra/oci/argocd/release.json`. No se usa `latest` ni un
canal flotante para instalar ArgoCD.

Se asignan requests/limits a sus siete controladores. Los requests de ArgoCD
suman aproximadamente 600m de CPU y 1152 MiB de memoria; los límites son por
contenedor y pueden sumar más CPU que el nodo. Es un presupuesto inicial para
este proyecto, pendiente de observar uso real después del apply. No se crean
nodos adicionales ni componentes HA.

Cloud-init conserva las reglas iptables esenciales de Ubuntu OCI, configura
kubeconfig `0600`, cifrado de Secrets y un menú GRUB de recuperación visible.
Instala K3s, espera su nodo, instala ArgoCD mediante server-side apply y espera
sus controladores. Crea el AppProject y conserva la Application en el nodo para
su activación administrativa única, después de Secrets y un digest validado. Los passwords/tokens de ArgoCD se generan en Kubernetes,
no desde Terraform, Cloud-init ni outputs.

## Always Free y permisos

Se mantienen 2 OCPU y boot de 50 GB. La memoria usa `instance_memory_in_gbs`,
con default de 8 GB y validación de enteros entre 8 y 12 GB. El plan exige la
**home region**.
La gratuidad depende del consumo agregado de toda la tenancy: revisar el cupo
A1 y los **200 GB compartidos** entre boot/block volumes antes de aprobar. No hay
NAT Gateway, Load Balancer OCI ni cambio automático a una forma de pago si falta
capacidad A1. El state y sus versiones consumen el cupo de Object Storage y
peticiones API. Las instancias Always Free inactivas pueden ser reclamadas.

La identidad OCI necesita administrar red, instancias y volúmenes en el
Compartment dedicado, además de consultar imágenes, AD y suscripciones
regionales. Bootstrap necesita crear/actualizar el bucket. El backend cotidiano
requiere leer el bucket y gestionar sus objetos, con alcance limitado al bucket:

```text
Allow group <grupo> to read buckets in compartment <compartment> where target.bucket.name = '<TF_STATE_BUCKET>'
Allow group <grupo> to manage objects in compartment <compartment> where target.bucket.name = '<TF_STATE_BUCKET>'
```

No se crean usuarios ni políticas IAM desde este código. El bucket tiene
`prevent_destroy`; no añadir retenciones inmutables que impidan borrar locks.
Una VM y local-path no aportan tolerancia a pérdida de nodo/volumen. El boot
volume se elimina al destruir/reemplazar la VM: respaldar datos y Secrets antes.

## Acceso administrativo cerrado por defecto

`ssh_allowed_cidr` es opcional, con default `""`; `null` conserva ese default. No
se crea regla TCP 22. Si se habilita explícitamente, solo acepta IPv4 `/24` a
`/32` y rechaza `0.0.0.0/0`. La clave pública SSH sigue siendo obligatoria y se
instala en el primer arranque; la privada nunca pasa por Terraform.

En Actions, `enable_public_ssh=false` por defecto también ignora una Variable
`OCI_SSH_ALLOWED_CIDR` antigua. Para administrar temporalmente, el operador puede
usar `201.183.52.61/32` con esa opción explícita y un plan aprobado; después
cerrarla con otro plan. Esto no requiere acceso SSH previo: usa la API OCI.

La subnet solo utiliza la Security List dedicada. **No se abre TCP 5432, 6443,
10250, NodePorts ni la interfaz ArgoCD.** Sus Services son ClusterIP y no se crea
un Ingress administrativo. La API se mantiene accesible dentro del clúster.

[ADMIN.md](ADMIN.md) detalla administración inicial, túneles locales para API/UI,
cambio de contraseña ArgoCD y recuperación mediante OCI Console Connection y
GRUB Ubuntu. La consola OCI no inicia una sesión Ubuntu automáticamente. El
procedimiento de recuperación es futuro y todavía no se ha probado en esta VM.

## GitOps y activación inicial

La Application `devsu` consulta mediante conexiones salientes:

```text
https://github.com/jeremymartinez01/devopsprueba2.git
revision: master
path: k8s/overlays/cloud
namespace destino: devsu-cloud
```

No depende de tu IP pública ni necesita que los runners accedan al clúster.
Tailscale puede evaluarse para administración privada, pero no se requiere para
el CD pull-based de ArgoCD y no se instalan sus credenciales ahora.

El AppProject limita el repositorio exacto, el clúster local y `devsu-cloud`.
No admite recursos de ámbito global: el namespace se crea junto con los Secrets
fuera de GitOps. Permite únicamente los tipos de aplicación y el RBAC mínimo del
smoke test. El clúster y el acceso al repositorio continúan siendo de confianza.

La Application habilita Auto Sync, Self Heal, Prune y reintentos; respeta las
réplicas del HPA. Protege el StatefulSet mediante confirmación de prune y conserva
los PVC. Las waves esperan PostgreSQL Healthy, ejecutan un único Job de
migraciones con advisory lock y luego despliegan Django. PostSync comprueba la
salud por Service/Ingress y al menos dos réplicas actualizadas disponibles.

Cloud-init **no activa la Application** antes de las credenciales: guarda su
manifiesto en `/opt/devsu/gitops/application.yaml`. Después de crear namespace y
Secrets por el canal privado y publicar el primer digest validado mediante CD,
el operador aplica ese manifiesto una vez. Las siguientes sincronizaciones son
automáticas. No aplicar únicamente recursos seleccionados: eso omite hooks.

La referencia del overlay cloud es la única fuente de imagen para Django,
migraciones y smoke. `cloud/migrations` es una entrada reutilizable interna, sin
referencia de imagen propia; ya no se aplica por separado. Antes de activar,
confirmar acceso a GHCR y sustituir el host de ejemplo `devsu.example.test` tanto
en Ingress como en ALLOWED_HOSTS. [CD](../docs/CD.md) describe la secuencia y el
rollback: revertir la imagen no revierte automáticamente el esquema de datos.

## Autenticación y Variables de infrastructure

Localmente provider y backend usan `~/.oci/config`, perfil `devops`, sin
modificarlo. En Actions se crea ese perfil fuera del checkout, con PEM/config
`0600`, y se elimina al terminar. No se introducen claves privadas como variables
Terraform ni como parámetros del backend. `production` no se utiliza aquí.

Secrets existentes:

```text
OCI_TENANCY_OCID, OCI_USER_OCID, OCI_FINGERPRINT,
OCI_PRIVATE_KEY, OCI_COMPARTMENT_OCID
```

| Variable | Uso |
| --- | --- |
| `OCI_REGION` | Home region; el perfil local utiliza `sa-bogota-1`. |
| `OCI_SSH_PUBLIC_KEY` | Pública OpenSSH de administración, obligatoria. |
| `OCI_INSTANCE_MEMORY_GBS` | Opcional: `8` por defecto; enteros de 8 a 12. Plan y apply comparan este valor. |
| `TF_STATE_BUCKET` | Nombre del bucket creado por bootstrap. |
| `TF_STATE_NAMESPACE` | Namespace Object Storage, necesario para backend. |
| `OCI_SSH_ALLOWED_CIDR` | **Opcional**. Ausente/vacío conserva SSH cerrado; para apertura temporal puede contener `201.183.52.61/32`. |

Obtener el namespace con una consulta de solo lectura:

```bash
oci os ns get --profile devops --query data --raw-output
```

## Validación sin crear infraestructura

Requiere Terraform **1.17.2**, kubectl con Kustomize, Python 3 y curl. El Terraform
local 1.16.0 anterior no cumple el pin; se usó un binario temporal verificado sin
reemplazar la instalación. Desde la raíz del repositorio:

```bash
terraform fmt -check -recursive infra
for root in infra/bootstrap infra/oci; do
  terraform -chdir="$root" init -backend=false -input=false -lockfile=readonly
  terraform -chdir="$root" validate
  terraform -chdir="$root" test
done
bash -n infra/scripts/configure-oci-auth.sh
bash infra/scripts/validate-gitops.sh
```

Los tests usan mock_provider y command=plan: no autentican contra OCI ni crean
locks remotos. El helper GitOps descarga/verifica el manifiesto y renderiza
Kustomize, sin apply ni conexión a un clúster. El workflow hace esas validaciones
sin Secrets en PR/push a master, incluyendo cambios de los archivos GitOps.

Resultados de esta entrega:

- fmt/init sin backend/validate correctos en ambos roots; **8 tests correctos**
  (2 bootstrap, 6 infraestructura, todos con mocks).
- Kustomize ArgoCD no-HA renderizado: Services ClusterIP, sin Ingress y una réplica
  por controlador, con requests/limits. Cloud, migraciones y Application renderizan.
- Cloud-init renderizado, YAML/shell válidos y user_data dentro del límite OCI.
- El controlador ArgoCD y los hooks se probaron en un laboratorio K3d aislado;
  véase [validación CD](../docs/CD-validation.md). El lock remoto, la instalación
  OCI y la recuperación serial requieren recursos que aún no se han autorizado.

## Bootstrap del backend: revisión antes de apply

El bucket debe existir antes de inicializar el backend remoto. Preparar y revisar
su plan (no crea recursos):

```bash
umask 077
cp -n infra/bootstrap/terraform.tfvars.example infra/bootstrap/terraform.tfvars
# Completar region, compartment_ocid y state_bucket.
terraform -chdir=infra/bootstrap init -input=false -lockfile=readonly
terraform -chdir=infra/bootstrap plan -out=bootstrap.tfplan
terraform -chdir=infra/bootstrap show bootstrap.tfplan
```

**Solo después de autorizar expresamente ese plan**, el operador ejecutaría:

```bash
terraform -chdir=infra/bootstrap apply bootstrap.tfplan
```

Este comando no se ha ejecutado. Guardar una copia segura del state local del
bootstrap fuera de Git. Si el bucket ya existe, inspeccionarlo e importarlo antes
de planificar; no intentar recrearlo a ciegas. Después del bootstrap aprobado:

```bash
terraform -chdir=infra/bootstrap output -json backend_config |
  python3 -c 'import json,sys; c=json.load(sys.stdin); print("\n".join(k + " = " + json.dumps(v) for k,v in c.items()))' \
  > infra/oci/backend.hcl
cp -n infra/oci/terraform.tfvars.example infra/oci/terraform.tfvars
# Completar OCIDs, región, clave pública; conservar ssh_allowed_cidr = "".
terraform -chdir=infra/oci init -input=false -lockfile=readonly -backend-config=backend.hcl
terraform -chdir=infra/oci plan -lock-timeout=5m -out=infrastructure.tfplan
terraform -chdir=infra/oci show infrastructure.tfplan
```

El backend nativo usa `infrastructure/terraform.tfstate` y un objeto `.lock` en el
mismo bucket, sin S3 ni nuevos secretos. No usar -lock=false. Opcionalmente, el
bootstrap puede migrarse después a otra key `bootstrap/terraform.tfstate` mediante
un bloque backend OCI y `init -migrate-state`, previa copia privada y revisión;
no reutilizar la key del stack principal. Plans, state, tfvars y backend.hcl están
ignorados en Git.

## Plan y apply mediante GitHub Actions

1. Publicar estos archivos en master; completar bootstrap aprobado y Variables.
2. Actions → Terraform → Run workflow, operación `plan`, rama `master`.
   Mantener `enable_public_ssh=false` para el aprovisionamiento normal.
3. Aprobar el Environment infrastructure si dispone de Required reviewers;
   descargar/revisar `plan.txt`. Guardar Run ID y SHA-256 del resumen.
4. Solo tras autorizar, ejecutar otro dispatch `apply` con ese Run ID/hash y la
   misma opción SSH. Se aplica el plan guardado, sin regenerarlo.
5. El job valida mismo repo/workflow/commit master/run exitoso/hash/backend/CIDR.
   Un cambio de código/configuración requiere otro plan; Terraform rechaza un
   plan obsoleto si cambió el state. El artefacto expira en un día.

Crear un Environment por sí solo no exige aprobación: configurar Required
reviewers y restricción de rama master cuando el plan/visibilidad de GitHub lo
permitan. El dispatch separado y hash revisado siguen siendo obligatorios.
El token solo usa contents:read y actions:read donde se necesita descargar el
plan. Los artefactos pueden contener identificadores de infraestructura: tratarlos
como sensibles; no contienen la clave API, credenciales Kubernetes ni kubeconfig.

## Secrets y comprobaciones posteriores

Seguir [SECRETS.md](SECRETS.md) tras el apply autorizado: acceso administrativo
privado, kubeconfig cloud separado, namespace y script de Secrets existente con
archivo privado fuera de Git. No se generan valores reales en esta entrega.
Las credenciales de repo/GHCR privado, si son necesarias, también se introducen
directamente en Kubernetes. Cambiar la contraseña inicial ArgoCD y conservar
backups fuera de la única VM. No activar sync antes de resolver Secrets,
acceso a imágenes y dominio; las migraciones ahora forman parte del sync hook.

Dentro de la sesión administrativa futura, verificar sin recuperar credenciales:

```bash
sudo cloud-init status --wait
sudo k3s kubectl get nodes -o wide
sudo k3s kubectl -n argocd get pods,service,applications,appprojects
```

Cambiar cloud-init no reejecuta el primer arranque. La selección automática de
una imagen Ubuntu nueva no reemplaza la VM por ignore_changes; adoptar otra
imagen necesita reemplazo explícito revisado. Ese reemplazo elimina los datos
locales si no se han respaldado antes.

## Referencias oficiales

- [Backend OCI y state locking](https://developer.hashicorp.com/terraform/language/backend/oci).
- [Always Free y cuotas agregadas](https://docs.oracle.com/en-us/iaas/Content/FreeTier/freetier_topic-Always_Free_Resources.htm).
- [ArgoCD instalación no-HA y compatibilidad](https://argo-cd.readthedocs.io/en/stable/operator-manual/installation/).
- [ArgoCD v3.6.3](https://github.com/argoproj/argo-cd/releases/tag/v3.6.3).
- [Sincronización automática de ArgoCD](https://argo-cd.readthedocs.io/en/stable/user-guide/auto_sync/).
- [OCI Console Connection](https://docs.oracle.com/en-us/iaas/Content/Compute/References/serialconsole.htm).
- [Aprobaciones mediante Environments](https://docs.github.com/en/actions/how-tos/deploy/configure-and-manage-deployments/manage-environments).

## Recuperar un apply parcial por falta de capacidad A1

`500 Out of host capacity` indica falta de hosts disponibles para esa combinación
de shape/AD/región. No es evidencia de que un Fault Domain esté fijado. El código
omite `fault_domain`, por lo que OCI elige automáticamente. La consulta real a
`sa-bogota-1` devolvió un solo AD; no hay otro AD regional al que cambiar aquí.
Reducir RAM puede mejorar las opciones de asignación, pero no garantiza capacidad.
No se implementa fallback a otra shape o región de pago ni un bucle de apply.

Terraform conserva en el backend los recursos que sí creó antes del fallo. No
eliminarlos, recrearlos, importarlos de nuevo ni volver a usar el plan anterior.
Con el backend remoto ya inicializado y el perfil `devops`:

```bash
TF_BIN="$HOME/.local/share/devsu/terraform/1.17.2/terraform"
"$TF_BIN" -chdir=infra/oci state list
"$TF_BIN" -chdir=infra/oci plan -lock-timeout=5m \
  -var-file=terraform.tfvars -out=capacity-retry.tfplan
"$TF_BIN" -chdir=infra/oci show capacity-retry.tfplan
```

Para la prueba inicial, `terraform.tfvars` utiliza:

```hcl
instance_memory_in_gbs = 8
```

En GitHub, `OCI_INSTANCE_MEMORY_GBS` en `infrastructure` puede omitirse para usar
8 o configurarse explícitamente a `8`. La memoria forma parte de los metadatos
comparados entre plan y apply: cambiarla tras aprobar un plan obliga a revisarlo
de nuevo. Los controles previos de Run ID, SHA-256, repo, workflow, rama, commit y
configuración del backend permanecen activos.

Después de publicar estos cambios, ejecutar **un nuevo workflow plan**, revisar
que solo se cree la instancia y usar **su nuevo Run ID y SHA-256** para solicitar
el apply autorizado. El plan local de revisión no es el artefacto de un run de
GitHub y no debe asociarse al Run ID del apply fallido. No se ejecutó apply ni
destroy durante esta revisión.

Referencias: [capacidad OCI](https://docs.oracle.com/en-us/iaas/Content/Compute/Tasks/troubleshooting-out-of-host-capacity.htm),
[applies parciales de Terraform](https://developer.hashicorp.com/terraform/tutorials/cli/apply#errors-during-apply).
