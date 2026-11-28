# Aprovisionamiento inicial de Kubernetes Secrets

Este procedimiento es posterior al `apply` de infraestructura autorizado. No se
han generado credenciales cloud ni ejecutado estos comandos contra OCI. La Application se activa una sola vez después de este bootstrap y del primer
digest validado. Preparar los Secrets por sí solo no despliega Django ni ejecuta
migraciones.

Las credenciales se generan o introducen directamente en Kubernetes durante una
sesión administrativa privada. No se incluyen valores reales en Git, variables
Terraform, outputs, cloud-init ni artefactos de Actions. El script existente
[`scripts/k8s-secrets.sh`](../scripts/k8s-secrets.sh) se reutiliza sin modificar.

## 1. Preparar acceso privado y kubeconfig separado

Seguir primero [el procedimiento administrativo](ADMIN.md). Si todavía no existe
una conexión privada de administración, se puede habilitar temporalmente SSH
solo desde una IP `/32` mediante un plan explícitamente aprobado. La clave
pública instalada en el primer arranque permite autenticar esa conexión; la
privada permanece en el equipo del administrador. SSH público sigue cerrado por
defecto.

En una terminal, mantener este túnel mientras se utiliza Kubernetes:

```bash
ssh -o IdentitiesOnly=yes -i /ruta/clave-deployment \
  -N -L 127.0.0.1:16443:127.0.0.1:6443 ubuntu@IP_PUBLICA
```

En otra terminal, copiar el kubeconfig administrativo directamente a un archivo
privado fuera del repositorio. El bloque rechaza sobrescribir un archivo
existente; no imprime el kubeconfig ni sus certificados privados:

```bash
(
  set -e
  set -C
  umask 077
  mkdir -p "$HOME/.config/devsu"
  ssh -o IdentitiesOnly=yes -i /ruta/clave-deployment ubuntu@IP_PUBLICA \
    'sudo cat /etc/rancher/k3s/k3s.yaml' \
    > "$HOME/.config/devsu/kubeconfig-cloud"
  chmod 600 "$HOME/.config/devsu/kubeconfig-cloud"
  kubectl --kubeconfig "$HOME/.config/devsu/kubeconfig-cloud" \
    config set-cluster default --server=https://127.0.0.1:16443
  DEVSU_CLOUD_CONTEXT="$(kubectl --kubeconfig "$HOME/.config/devsu/kubeconfig-cloud" \
    config current-context)"
  kubectl --kubeconfig "$HOME/.config/devsu/kubeconfig-cloud" \
    config rename-context "$DEVSU_CLOUD_CONTEXT" devsu-cloud
)
```

Si ya existe ese archivo, verificarlo y reutilizarlo; no extraer repetidamente
nuevas copias. Comprobar únicamente el contexto y la conectividad:

```bash
kubectl --kubeconfig "$HOME/.config/devsu/kubeconfig-cloud" config current-context
kubectl --kubeconfig "$HOME/.config/devsu/kubeconfig-cloud" \
  --context devsu-cloud get nodes
```

El kubeconfig cloud se mantiene separado del contexto K3d. No combinarlo con
`~/.kube/config` ni usar el contexto implícito al aprovisionar Secrets.

## 2. Crear únicamente el namespace

Ejecutar desde la raíz del repositorio:

```bash
kubectl --kubeconfig "$HOME/.config/devsu/kubeconfig-cloud" \
  --context devsu-cloud create namespace devsu-cloud --dry-run=client -o yaml |
  kubectl --kubeconfig "$HOME/.config/devsu/kubeconfig-cloud" \
    --context devsu-cloud apply --server-side --field-manager=devsu-bootstrap -f -
```

Esta operación no aplica Deployments, StatefulSets ni Jobs. Los nombres de base
y usuario del archivo siguiente deben coincidir con el ConfigMap del overlay
cloud; los valores iniciales son `devsu` y `devsu`.

## 3. Generar el archivo privado de la aplicación

Crear un archivo específico para cloud, distinto de `k8s-local.env`. El generador
usa creación exclusiva y permisos `0600`: si ya existe, se detiene conservando
sus valores. No ejecutar con shell tracing (`set -x`) ni imprimir su contenido.

```bash
python3 - <<'PY'
import os
from pathlib import Path
import secrets

path = Path.home() / ".config/devsu/k8s-cloud.env"
path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
try:
    descriptor = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
except FileExistsError:
    raise SystemExit("El archivo cloud ya existe; reutilizarlo sin regenerar credenciales.")
with os.fdopen(descriptor, "w") as stream:
    stream.write("DJANGO_SECRET_KEY=" + secrets.token_urlsafe(64) + "\n")
    stream.write("POSTGRES_PASSWORD=" + secrets.token_urlsafe(32) + "\n")
    stream.write("POSTGRES_DB=devsu\nPOSTGRES_USER=devsu\n")
print("Archivo cloud privado creado; valores no mostrados.")
PY
```

No pasar esos valores como argumentos CLI, pegarlos en el historial del shell o
exportarlos como variables Terraform. Conservar una copia privada segura fuera
de la VM para una eventual recuperación.

## 4. Aplicar los Secrets mediante stdin

Usar las tres variables de contexto explícitamente para evitar los defaults
locales del script:

```bash
KUBECONFIG="$HOME/.config/devsu/kubeconfig-cloud" \
KUBE_CONTEXT=devsu-cloud NAMESPACE=devsu-cloud \
  bash scripts/k8s-secrets.sh "$HOME/.config/devsu/k8s-cloud.env"
```

El script valida que el archivo esté fuera del repositorio, tenga permisos
privados y contenga campos permitidos. Construye `DATABASE_URL` con la contraseña
codificada correctamente y aplica por stdin, mediante server-side apply:

| Secret | Campos |
| --- | --- |
| `django-secrets` | `DJANGO_SECRET_KEY`, `DATABASE_URL` |
| `postgres-credentials` | `POSTGRES_PASSWORD` |

Solo muestra nombres de recursos. No genera manifiestos con credenciales ni una
anotación `last-applied-configuration` que las duplique. Verificar su existencia
sin recuperar los valores:

```bash
kubectl --kubeconfig "$HOME/.config/devsu/kubeconfig-cloud" \
  --context devsu-cloud -n devsu-cloud get secret \
  django-secrets postgres-credentials -o name
```

Los Secrets de aplicación son responsabilidad del administrador y están fuera
de GitOps. El AppProject limita su gestión de recursos Secret; los Deployments
sí pueden consumir los Secrets preexistentes mediante referencias. No añadirles
anotaciones de tracking de ArgoCD ni etiquetas `app.kubernetes.io/instance` de la
Application: ArgoCD no debe adoptarlos ni eliminarlos durante un prune.

Antes de activar la Application, confirmar que CI/CD ya publicó en Git un digest
validado, que las credenciales están listas y que la imagen es accesible. El
namespace creado aquí queda fuera de la propiedad de ArgoCD; no se elimina por
prune. No ejecutar el Job de migraciones por separado: ahora es un hook Sync
posterior a PostgreSQL y anterior al Deployment. La activación inicial y los
controles Synced/Healthy están en [CD](../docs/CD.md).

## 5. Acceso al repositorio Git, si es privado

Un repositorio público no necesita credenciales de lectura. Para uno privado,
ArgoCD necesita su propia credencial de solo lectura; no reutilizar la API key
OCI, la clave SSH administrativa de la VM ni el `GITHUB_TOKEN` de un job.

La Application preparada usa una URL HTTPS. Para conservarla, utilizar una
credencial GitHub limitada a lectura del repositorio, por ejemplo un token
fine-grained con acceso solo a este repositorio y `Contents: read`. Desde la
interfaz privada de ArgoCD, abrir **Settings → Repositories → Connect Repo**,
introducir exactamente la URL HTTPS de la Application, el usuario y el token.
ArgoCD lo almacena como un Secret en el namespace `argocd`. No incluir el token
dentro de la URL ni pasarlo como argumento CLI.

Una deploy key de solo lectura es otra opción. En ese caso, cambiar primero la
URL a SSH en **ambos** `k8s/argocd/project.yaml` y `application.yaml`; una clave
SSH no autentica la URL HTTPS actual. Guardar su privada en un archivo `0600`
fuera del repositorio e introducirla mediante la interfaz privada. Mantener la
verificación del host SSH.

Para acceder a esa interfaz a través del API ya tunelizado:

```bash
kubectl --kubeconfig "$HOME/.config/devsu/kubeconfig-cloud" \
  --context devsu-cloud -n argocd port-forward --address=127.0.0.1 \
  service/argocd-server 18443:443
```

Abrir `https://127.0.0.1:18443` desde el mismo equipo. La contraseña inicial de
ArgoCD se genera en runtime y reside en `argocd-initial-admin-secret`; no se
obtiene de Terraform ni se publica en outputs. Recuperarla únicamente durante la
sesión administrativa privada, cambiarla al primer acceso y completar las
indicaciones de [ADMIN.md](ADMIN.md). No pasar la contraseña a comandos como
argumento ni registrarla en evidencias.

La conexión al repositorio solo prepara lectura. No habilita sincronización
automática ni modifica imágenes o manifiestos desde Actions.

## 6. GHCR privado, si corresponde

Las imágenes públicas de GHCR se pueden descargar anónimamente. Para imágenes
privadas, Kubernetes necesita un `imagePullSecret` en `devsu-cloud` y una
referencia `imagePullSecrets` en los Pods de Django, migraciones y smoke del
overlay cloud. Añadir la misma referencia a los tres antes de activar la
Application si GHCR es privado; con imagen pública no se requiere esa credencial.

Usar una credencial autorizada de lectura de paquetes, por ejemplo un PAT
classic con `read:packages` y acceso al paquete. No usar el `GITHUB_TOKEN` temporal
de Actions como credencial permanente del clúster.

Preparar fuera de Git un archivo privado
`$HOME/.config/devsu/ghcr-cloud.dockerconfigjson`, con permisos `0600`. Debe
contener una configuración Docker de autenticación para `ghcr.io`, con
`auths.ghcr.io.auth` generado a partir del usuario y token mediante un medio
privado. Base64 solo codifica esos valores; no los cifra. No copiar directamente
un `config.json` que únicamente haga referencia a `credsStore` o
`credHelpers`: Kubernetes no puede consultar el llavero local de Docker Desktop.
No introducir el token en comandos CLI, historial ni evidencias.

Una vez preparado ese archivo, aplicar su contenido por stdin:

```bash
kubectl --kubeconfig "$HOME/.config/devsu/kubeconfig-cloud" \
  --context devsu-cloud -n devsu-cloud create secret generic ghcr-pull \
  --type=kubernetes.io/dockerconfigjson \
  --from-file=.dockerconfigjson="$HOME/.config/devsu/ghcr-cloud.dockerconfigjson" \
  --dry-run=client -o json |
  kubectl --kubeconfig "$HOME/.config/devsu/kubeconfig-cloud" \
    --context devsu-cloud -n devsu-cloud apply --server-side \
    --field-manager=devsu-secrets -f -
```

El JSON de autenticación es confidencial. No añadirlo a Git, Terraform o
cloud-init. El Secret por sí solo no activa ningún despliegue.

## Rotación y recuperación

- Reaplicar el archivo privado con los mismos valores es idempotente; no regenerar
  contraseñas cada vez que se ejecuta el bootstrap.
- Cambiar `POSTGRES_PASSWORD` en un Secret no cambia el rol de una base ya
  inicializada en el PVC. Coordinar `ALTER ROLE`, los Secrets y la reconexión de
  Django durante una ventana aprobada, sin introducir contraseñas en argumentos
  CLI o logs.
- Las variables de entorno de Pods existentes no se actualizan al modificar un
  Secret. Reiniciar los consumidores de forma controlada; verificar readiness.
- Rotar credenciales de repositorio y GHCR manteniendo primero válida la nueva
  credencial y revocando la anterior tras comprobar lectura/pulls.
- El cifrado de Secrets de K3s protege su almacenamiento en el datastore; no
  sustituye copias de seguridad ni evita que administradores autorizados puedan
  leerlos. Un backup restaurable necesita también proteger su material de
  cifrado y sus credenciales fuera de la única VM.
- Al terminar, cerrar los port-forwards y retirar cualquier regla SSH `/32`
  temporal mediante el procedimiento aprobado. Conservar el mecanismo de
  recuperación descrito en [ADMIN.md](ADMIN.md).

Referencias: [repositorios privados de ArgoCD](https://argo-cd.readthedocs.io/en/stable/user-guide/private-repositories/)
y [autenticación y visibilidad en GHCR](https://docs.github.com/en/packages/working-with-a-github-packages-registry/working-with-the-container-registry).
