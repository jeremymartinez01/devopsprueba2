# Kubernetes local

Utilicé K3d para ejecutar Django y PostgreSQL en el Mac. Kustomize mantiene una base
común y separa la configuración local de la de OCI. Ejecutar desde la raíz del repo,
con Docker Desktop activo, K3d, Python 3 y `kubectl` 1.35 o 1.36 para K3s 1.35.

## URL local

Abrir **http://devsu.local:8080/api/users/**. Para usar el navegador, agregar esta
entrada a `/etc/hosts` si todavía no existe:

```text
127.0.0.1 devsu.local
```

También se puede comprobar sin modificar ese archivo:

```bash
curl -i -H 'Host: devsu.local' http://127.0.0.1:8080/api/users/
```

El Ingress necesita ese host. La ruta `/` no tiene una página de inicio.

## Preparar el entorno

Verificar el clúster existente antes de crear uno:

```bash
k3d cluster list
export KUBE_CONTEXT=k3d-devops-demo
export NAMESPACE=devsu-local
kubectl --context "$KUBE_CONTEXT" get nodes
```

Solo si no existe:

```bash
k3d cluster create devops-demo --servers 1 --agents 2 \
  --image rancher/k3s:v1.35.5-k3s1 --port '127.0.0.1:8080:80@loadbalancer'
```

Construir e importar las imágenes cuando sea necesario:

```bash
export DEVSU_LOCAL_IMAGE=devsu-demo:d9b069a154843d1dbf13ab7af6f45c713a200f56
docker build --pull -t "$DEVSU_LOCAL_IMAGE" ./devsu-demo-devops-python
docker pull postgres:18.7-bookworm
k3d image import "$DEVSU_LOCAL_IMAGE" postgres:18.7-bookworm --cluster devops-demo
```

Para cambiar de versión, actualizar el mismo tag en `overlays/local/kustomization.yaml`
y `overlays/local/migrations/kustomization.yaml`. Django y el Job deben usar la misma imagen.

## Secrets y primer despliegue

Reutilizar `$HOME/.config/devsu/k8s-local.env`, con permisos `600`. En otra máquina,
crear el archivo fuera del repo usando [esta plantilla](../scripts/k8s-secrets.env.example)
y sustituir los ejemplos por valores privados. No regenerar la contraseña de una base
ya inicializada: cambiar el Secret no cambia la contraseña guardada en PostgreSQL.

```bash
kubectl --context "$KUBE_CONTEXT" apply -k k8s/overlays/local \
  -l app.kubernetes.io/component=namespace
chmod 600 "$HOME/.config/devsu/k8s-local.env"
bash scripts/k8s-secrets.sh "$HOME/.config/devsu/k8s-local.env"
kubectl --context "$KUBE_CONTEXT" -n "$NAMESPACE" apply -k k8s/overlays/local \
  -l 'app.kubernetes.io/component in (configuration,database)'
kubectl --context "$KUBE_CONTEXT" -n "$NAMESPACE" rollout status statefulset/postgres --timeout=180s
kubectl --context "$KUBE_CONTEXT" -n "$NAMESPACE" create -k k8s/overlays/local/migrations
kubectl --context "$KUBE_CONTEXT" -n "$NAMESPACE" wait \
  --for=condition=complete job/devsu-migrate --timeout=180s
```

Continuar solo si el Job termina correctamente. Las réplicas de Django no ejecutan
migraciones al arrancar. Para repetirlas, verificar que el Job anterior esté terminado
(`Complete` o `Failed`) y borrarlo antes del nuevo `create`; si sigue activo, esperar.
El Job también puede desaparecer por su TTL. Consultar sus logs si falla.

```bash
kubectl --context "$KUBE_CONTEXT" -n "$NAMESPACE" apply -k k8s/overlays/local
kubectl --context "$KUBE_CONTEXT" -n "$NAMESPACE" rollout status deployment/django --timeout=180s
kubectl --context "$KUBE_CONTEXT" -n "$NAMESPACE" get pods,hpa,pdb,pvc,ingress
curl -i -H 'Host: devsu.local' http://127.0.0.1:8080/health/live/
curl -i -H 'Host: devsu.local' http://127.0.0.1:8080/health/ready/
```

La aplicación tiene entre dos y cuatro réplicas, probes y recursos definidos.
El rolling update conserva las réplicas disponibles (`maxUnavailable: 0`, `maxSurge: 1`).
La anti-affinity es preferente, por lo que también permite ejecutarlas en un solo nodo.

## Carga y recuperación

Verificar que Metrics Server entrega datos. Ejecutar la carga y observar el HPA
en otra terminal; no usar `kubectl scale` ni reaplicar el overlay durante la medición:

```bash
kubectl --context "$KUBE_CONTEXT" -n "$NAMESPACE" top pods
python3 scripts/k8s-load.py --seconds 60 --concurrency 4
kubectl --context "$KUBE_CONTEXT" -n "$NAMESPACE" get hpa django --watch
```

El script falla si encuentra cualquier error. El HPA tiene objetivo de CPU del 60 %
y espera al menos 60 segundos antes de reducir réplicas, además de la demora de métricas.

Para comprobar recuperación, borrar **un** Pod Django elegido con `get pods` y esperar
su reemplazo. Para comprobar persistencia, crear un usuario por la API, guardar su ID,
reiniciar PostgreSQL y consultar ese mismo usuario cuando Django vuelva a estar Ready:

```bash
kubectl --context "$KUBE_CONTEXT" -n "$NAMESPACE" get pods -o wide
kubectl --context "$KUBE_CONTEXT" -n "$NAMESPACE" rollout restart statefulset/postgres
kubectl --context "$KUBE_CONTEXT" -n "$NAMESPACE" rollout status statefulset/postgres --timeout=180s
kubectl --context "$KUBE_CONTEXT" -n "$NAMESPACE" get pvc data-postgres-0
```

No borrar el PVC ni el namespace. PostgreSQL tiene una sola réplica y un volumen
`local-path` de 2 GiB: conserva datos al recrear el Pod, pero no replica el disco.
El PDB conserva al menos una réplica web durante desalojos; no bloquea un `delete pod`.

En la validación local del 27/11/2026 quedaron tres nodos Ready, Django 2/2 y PostgreSQL
1/1. El reemplazo de un Pod web mantuvo 51 consultas sin errores; PostgreSQL conservó
el dato de prueba y el mismo PVC. La carga produjo 80.495 peticiones, con un timeout,
y el HPA pasó de 2 a 4 y volvió a 2. No fue una prueba de carga sin errores.

Para detener sin eliminar el clúster: `k3d cluster stop devops-demo`; para continuar:
`k3d cluster start devops-demo`. El flujo ArgoCD y el estado de OCI están en el
[README principal](../README.md).
