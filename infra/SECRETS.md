# Secrets y activación de ArgoCD

Reutilicé `scripts/k8s-secrets.sh` para crear credenciales fuera de Git y Terraform.
Ejecutar cuando exista la VM, antes del sync; GitHub no transfiere sus Secrets.

## Conectar al clúster cloud

Seguir [ADMIN.md](ADMIN.md). En el Mac, mantener abierto el túnel de la API:

```bash
ssh -o IdentitiesOnly=yes -i /ruta/clave-deployment -N \
  -L 127.0.0.1:16443:127.0.0.1:6443 ubuntu@IP_PUBLICA
```

En otra terminal, copiar el kubeconfig una sola vez, separado de K3d:

```bash
(
  set -eC
  umask 077
  mkdir -p "$HOME/.config/devsu"
  ssh -o IdentitiesOnly=yes -i /ruta/clave-deployment ubuntu@IP_PUBLICA \
    'sudo cat /etc/rancher/k3s/k3s.yaml' > "$HOME/.config/devsu/kubeconfig-cloud"
)
export KUBECONFIG="$HOME/.config/devsu/kubeconfig-cloud"
kubectl config set-cluster default --server=https://127.0.0.1:16443
# En una copia nueva de K3s, el contexto inicial es default.
kubectl config rename-context default devsu-cloud
kubectl --context devsu-cloud get nodes
```

Si el archivo existe, reutilizarlo sin renombrar de nuevo el contexto.
Mantener permisos `600` y no imprimir su contenido.

## Crear credenciales y namespace

Desde la raíz, generar el archivo cloud; si existe, reutilizar sus valores:

```bash
python3 - <<'PYSECRETS'
from pathlib import Path
import os
import secrets

path = Path.home() / '.config/devsu/k8s-cloud.env'
path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
with os.fdopen(fd, 'w') as stream:
    stream.write('DJANGO_SECRET_KEY=' + secrets.token_urlsafe(64) + '\n')
    stream.write('POSTGRES_PASSWORD=' + secrets.token_urlsafe(32) + '\n')
    stream.write('POSTGRES_DB=devsu\nPOSTGRES_USER=devsu\n')
PYSECRETS
kubectl --context devsu-cloud create namespace devsu-cloud --dry-run=client -o yaml |
  kubectl --context devsu-cloud apply --server-side --field-manager=devsu-bootstrap -f -
KUBE_CONTEXT=devsu-cloud NAMESPACE=devsu-cloud \
  bash scripts/k8s-secrets.sh "$HOME/.config/devsu/k8s-cloud.env"
kubectl --context devsu-cloud -n devsu-cloud get secret \
  django-secrets postgres-credentials -o name
```

El script aplica por stdin sin mostrar valores. Usuario y base deben coincidir
con el ConfigMap. Namespace y Secrets quedan fuera de ArgoCD; no añadirles su
tracking. Respaldar el archivo fuera de la VM. Rotar PostgreSQL requiere cambiar
también el rol de la base y reconectar sus consumidores.

## Primer sync

Comprobar el digest validado publicado por CI/CD y cambiar `devsu.example.test`
en Ingress y `DJANGO_ALLOWED_HOSTS`. Repo e imagen públicos no requieren tokens.
Para un repo privado, añadir lectura en ArgoCD (**Settings → Repositories**).
Para GHCR privado, crear un `imagePullSecret` desde un archivo Docker privado y
referenciarlo en Django, migraciones y smoke. No usar el GITHUB_TOKEN temporal
como credencial permanente ni guardar tokens en Git o logs.

Activar una sola vez desde la sesión de la VM:

```bash
sudo k3s kubectl apply -f /opt/devsu/gitops/application.yaml
sudo k3s kubectl -n argocd get application devsu \
  -o jsonpath='{.status.sync.status}{" "}{.status.health.status}{" "}{.status.operationState.phase}{"\n"}'
sudo k3s kubectl -n devsu-cloud get deployment,statefulset,pods,pvc,jobs
```

Esperar `Synced`, `Healthy` y `Succeeded`, dos réplicas Django disponibles y smoke
PostSync correcto. Verificar Ingress: publicar en Git no confirma el despliegue.
No ejecutar migraciones aparte; el hook espera PostgreSQL y bloquea la versión
si falla. Revertir la imagen no revierte el esquema. Cerrar túneles y retirar SSH.
