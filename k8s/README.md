# Kubernetes local con Kustomize y K3d

Esta fase despliega la aplicación y PostgreSQL en Kubernetes. La base reutilizable
está en `base/`; `overlays/local/` configura el namespace, host, imagen y clase de
almacenamiento del entorno local. No incluye Terraform ni despliegue productivo.

Ejecutar los comandos desde la raíz de `devopsprueba2`, con Docker en ejecución,
K3d, `kubectl` y Python 3 disponibles. `kubectl kustomize` y `kubectl apply -k`
permiten trabajar sin instalar el binario independiente de Kustomize.

Para K3s 1.35, usar preferentemente `kubectl` 1.35 o 1.36. Kubernetes admite
[una versión menor de diferencia entre cliente y servidor](https://kubernetes.io/releases/version-skew-policy/#kubectl).
Los manifiestos también se validaron con `kubectl` 1.35.5, sin reemplazar el
cliente instalado en el Mac.

## Arquitectura

```text
Cliente: localhost:8080, Host devsu.local
                    |
                 Traefik
                    |
          Ingress -> Service django:8000
                    |
              Deployment django
                2..4 réplicas
                    |
             Service postgres:5432
                    |
             StatefulSet postgres
                1 réplica
                    |
          PVC data-postgres-0, 2 GiB

Job devsu-migrate -> PostgreSQL (ejecución independiente antes de Django)
```

| Recurso | Configuración |
| --- | --- |
| Namespace | `devsu-demo` en la base; `devsu-local` en el overlay local. |
| Deployment Django | Dos réplicas iniciales, usuario `10001`, filesystem de solo lectura y `/tmp` escribible. |
| Service Django | `ClusterIP`, puerto 8000; sin NodePort. |
| ConfigMap | Configuración no sensible de Django y nombres del usuario/base PostgreSQL. |
| Secrets | `django-secrets` y `postgres-credentials`, creados fuera de los manifiestos versionados. |
| Ingress | Clase `traefik`, host local `devsu.local`. |
| HPA | CPU objetivo 60 %, mínimo dos y máximo cuatro réplicas. |
| PDB | Mantiene al menos una réplica disponible ante disrupciones que utilicen la API de Eviction. |
| StatefulSet PostgreSQL | Una réplica y Service headless para DNS interno. |
| Almacenamiento | PVC de 2 GiB, `ReadWriteOnce`; overlay local con StorageClass `local-path`. |
| Job de migraciones | `devsu-migrate`, separado de la base que levanta la aplicación. |

Django solicita `100m` de CPU y `128Mi` de memoria por Pod; limita su uso a
`500m` y `256Mi`. PostgreSQL solicita `100m` y `128Mi`, con límites de `500m` y
`512Mi`. El Job solicita `100m` y `128Mi`, con límites de `500m` y `256Mi`.

El Deployment usa rolling updates con `maxUnavailable: 0`, `maxSurge: 1` y
`minReadySeconds: 5`. Hace falta capacidad para una réplica adicional durante una
actualización. La anti-affinity es preferente por hostname de nodo: intenta
separar réplicas, pero no impide colocarlas juntas en un clúster de un solo nodo.

La startup probe y la liveness probe consultan `/health/live/`, sin depender de la
base. La readiness probe consulta `/health/ready/`, que ejecuta `SELECT 1`. Si falla
PostgreSQL, los Pods web pueden seguir vivos mientras dejan de recibir tráfico
por el Service. Las probes incluyen un Host permitido para evitar errores 400.

El contenedor oficial de PostgreSQL inicializa los permisos del volumen y luego
ejecuta el servidor con su usuario. PostgreSQL 18 utiliza el montaje
`/var/lib/postgresql`, con sus datos en `18/docker`.

El `POSTGRES_USER` del contenedor oficial es un superusuario de inicialización.
Este ejemplo lo reutiliza para el entorno local; una cuenta separada con menores
privilegios queda para el despliegue productivo.

## 1. Preparar el clúster y las imágenes

El entorno utilizado tiene un servidor y dos agentes en el clúster `devops-demo`.
No recrearlo si ya existe:

```bash
k3d cluster list
kubectl --context k3d-devops-demo get nodes
kubectl --context k3d-devops-demo -n kube-system get deployment traefik metrics-server
kubectl --context k3d-devops-demo get storageclass local-path
```

Solo si todavía no existe el clúster:

```bash
k3d cluster create devops-demo \
  --servers 1 --agents 2 \
  --image rancher/k3s:v1.35.5-k3s1 \
  --port '127.0.0.1:8080:80@loadbalancer'
```

K3s instala Traefik, Metrics Server y `local-path` por defecto. Deben estar
disponibles antes de comprobar Ingress y HPA. Todos los comandos siguientes
seleccionan contexto y namespace explícitamente:

```bash
export KUBE_CONTEXT=k3d-devops-demo
export NAMESPACE=devsu-local
export DEVSU_LOCAL_IMAGE=devsu-demo:d9b069a154843d1dbf13ab7af6f45c713a200f56

docker build --pull --tag "$DEVSU_LOCAL_IMAGE" ./devsu-demo-devops-python
docker pull postgres:18.7-bookworm
k3d image import "$DEVSU_LOCAL_IMAGE" postgres:18.7-bookworm --cluster devops-demo
```

El tag anterior está fijado en **dos** archivos:

- `k8s/overlays/local/kustomization.yaml`, para el Deployment.
- `k8s/overlays/local/migrations/kustomization.yaml`, para el Job.

Para otra versión, actualizar ambos pins al mismo identificador y construir o
importar esa imagen. No sustituir automáticamente el tag por `git rev-parse HEAD`
sin actualizar los dos manifiestos. El Job y la aplicación deben usar exactamente
la misma versión. El overlay local usa imágenes importadas en los nodos y
`imagePullPolicy: IfNotPresent`.

## 2. Crear el namespace y los Secrets fuera de Git

Primero se crea únicamente el Namespace:

```bash
kubectl --context "$KUBE_CONTEXT" apply -k k8s/overlays/local \
  -l app.kubernetes.io/component=namespace
```

El archivo de credenciales utilizado es
`$HOME/.config/devsu/k8s-local.env`. Está fuera del repositorio y debe tener
permisos `600`. Reutilizar el archivo existente; no regenerar contraseñas en cada
despliegue ni imprimir su contenido.

En una máquina nueva, este ejemplo crea valores aleatorios **solo si el archivo
no existe**, sin mostrarlos y sin ejecutar el contenido como código shell:

```bash
(
  umask 077
  python3 - <<'PY'
from pathlib import Path
import secrets

path = Path.home() / '.config/devsu/k8s-local.env'
path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
try:
    with path.open('x') as stream:
        stream.write('DJANGO_SECRET_KEY=' + secrets.token_urlsafe(64) + '\n')
        stream.write('POSTGRES_PASSWORD=' + secrets.token_urlsafe(32) + '\n')
        stream.write('POSTGRES_DB=devsu\nPOSTGRES_USER=devsu\n')
except FileExistsError:
    pass
PY
)
chmod 600 "$HOME/.config/devsu/k8s-local.env"
bash scripts/k8s-secrets.sh "$HOME/.config/devsu/k8s-local.env"
```

La plantilla sin credenciales reales está en `scripts/k8s-secrets.env.example`.
`POSTGRES_DB` y `POSTGRES_USER` deben coincidir con `devsu-config`. El script
valida el archivo externo, codifica la contraseña correctamente dentro de
`DATABASE_URL` y aplica los Secrets mediante server-side apply. No genera YAML
con credenciales en el repositorio ni imprime sus valores.

La codificación base64 de Kubernetes **no es cifrado**. Quien tenga permisos para
leer los Secrets puede recuperar sus valores; mantener controlado el acceso al
clúster. Actualizar el Secret de PostgreSQL no cambia la contraseña de una base
ya inicializada en el PVC: la rotación requiere actualizar también el rol dentro
de PostgreSQL. El script puede reaplicarse con el mismo archivo para conservar
los valores existentes.

Las variables de entorno de un Pod ya iniciado no se refrescan al actualizar un
Secret. Tras una rotación compatible de credenciales, reiniciar Django y esperar
su recuperación:

```bash
kubectl --context "$KUBE_CONTEXT" -n "$NAMESPACE" rollout restart deployment/django
kubectl --context "$KUBE_CONTEXT" -n "$NAMESPACE" rollout status \
  deployment/django --timeout=180s
```

## 3. Levantar PostgreSQL y ejecutar las migraciones

Aplicar primero la configuración y la base, sin iniciar todavía Django:

```bash
kubectl --context "$KUBE_CONTEXT" -n "$NAMESPACE" apply \
  -k k8s/overlays/local \
  -l 'app.kubernetes.io/component in (configuration,database)'
kubectl --context "$KUBE_CONTEXT" -n "$NAMESPACE" rollout status \
  statefulset/postgres --timeout=180s
kubectl --context "$KUBE_CONTEXT" -n "$NAMESPACE" get pvc
```

Crear el Job de migraciones independiente y esperar su resultado:

```bash
kubectl --context "$KUBE_CONTEXT" -n "$NAMESPACE" create \
  -k k8s/overlays/local/migrations
kubectl --context "$KUBE_CONTEXT" -n "$NAMESPACE" wait \
  --for=condition=complete job/devsu-migrate --timeout=180s
kubectl --context "$KUBE_CONTEXT" -n "$NAMESPACE" logs job/devsu-migrate
```

Si el Job falla, revisar sus logs y resolver la causa antes de continuar. El Job
tiene `parallelism: 1`, `completions: 1`, `backoffLimit: 0` y nombre fijo. Un segundo
`create` mientras exista `devsu-migrate` falla con `AlreadyExists` y no lanza otra
migración. No se ejecutan migraciones desde el Deployment, sus réplicas ni el
arranque de Gunicorn. Kubernetes no ofrece una garantía absoluta de ejecución
exactamente una vez, por lo que la operación debe serializarse por despliegue.

El Job queda fuera de `k8s/base/kustomization.yaml`. Aplicar el overlay de la
aplicación posteriormente no vuelve a crearlo. Kubernetes puede eliminar un Job
terminado después de su TTL de una hora.

### Nueva ejecución en una versión posterior

Antes de volver a crear un Job existente, comprobar que tenga una condición
terminal `Complete` o `Failed`:

```bash
kubectl --context "$KUBE_CONTEXT" -n "$NAMESPACE" get job devsu-migrate \
  -o 'jsonpath={range .status.conditions[?(@.status=="True")]}{.type}{"\n"}{end}'
kubectl --context "$KUBE_CONTEXT" -n "$NAMESPACE" logs job/devsu-migrate
```

Solo si está terminado, borrarlo y esperar la eliminación de sus Pods:

```bash
kubectl --context "$KUBE_CONTEXT" -n "$NAMESPACE" delete job devsu-migrate --wait=true
```

Si sigue ejecutándose, no borrarlo ni lanzar un Job paralelo. Si ya fue eliminado
por el TTL, pasar directamente al `create`. Después de fijar la nueva imagen en
ambos overlays, repetir la creación y la espera del Job, y actualizar Django
únicamente cuando termine correctamente.

## 4. Levantar Django y comprobar Ingress

```bash
kubectl --context "$KUBE_CONTEXT" -n "$NAMESPACE" apply -k k8s/overlays/local
kubectl --context "$KUBE_CONTEXT" -n "$NAMESPACE" rollout status \
  deployment/django --timeout=180s
kubectl --context "$KUBE_CONTEXT" -n "$NAMESPACE" get pods -o wide
kubectl --context "$KUBE_CONTEXT" -n "$NAMESPACE" get \
  deployment,statefulset,service,ingress,hpa,pdb,pvc

curl -i -H 'Host: devsu.local' http://127.0.0.1:8080/health/live/
curl -i -H 'Host: devsu.local' http://127.0.0.1:8080/health/ready/
curl -i -H 'Host: devsu.local' http://127.0.0.1:8080/api/users/
```

Estas peticiones atraviesan Traefik e Ingress. El header `Host` permite probarlas
sin editar `/etc/hosts`. Para abrir `http://devsu.local:8080/api/` en el navegador,
resolver `devsu.local` a `127.0.0.1`, por ejemplo mediante una entrada local en
`/etc/hosts`. HTTP en este entorno es para la prueba local; no sustituye TLS y la
configuración de acceso que necesitaría un despliegue productivo.

Para verificar DNS, Service y base desde un Pod web:

```bash
kubectl --context "$KUBE_CONTEXT" -n "$NAMESPACE" exec deployment/django -- \
  python -c 'import socket; print(socket.gethostbyname("postgres"))'
kubectl --context "$KUBE_CONTEXT" -n "$NAMESPACE" exec deployment/django -- \
  python -c 'import urllib.request; print(urllib.request.urlopen("http://django:8000/health/ready/").status)'
```

## 5. Persistencia de PostgreSQL

Crear un usuario de prueba y guardar su identificador. Utilizar otro DNI si ya
existe el ejemplo:

```bash
DEVSU_CREATE_RESPONSE="$(curl -fsS -H 'Host: devsu.local' \
  -H 'Content-Type: application/json' \
  -d '{"dni":"K8S-PERSIST1","name":"Persistent user"}' \
  http://127.0.0.1:8080/api/users/)"
DEVSU_USER_ID="$(printf '%s' "$DEVSU_CREATE_RESPONSE" | \
  python3 -c 'import json,sys; print(json.load(sys.stdin)["id"])')"

kubectl --context "$KUBE_CONTEXT" -n "$NAMESPACE" rollout restart statefulset/postgres
kubectl --context "$KUBE_CONTEXT" -n "$NAMESPACE" rollout status \
  statefulset/postgres --timeout=180s
kubectl --context "$KUBE_CONTEXT" -n "$NAMESPACE" get pvc data-postgres-0
curl -i -H 'Host: devsu.local' \
  "http://127.0.0.1:8080/api/users/$DEVSU_USER_ID/"
```

El StatefulSet recrea su Pod utilizando el mismo PVC. Puede haber indisponibilidad
breve mientras reinicia la única base y las readiness probes vuelven a pasar.
Reintentar la consulta cuando Django esté Ready si se ejecutó antes de esa
recuperación.

`local-path` conserva los datos al recrear el Pod en el nodo que posee el volumen;
no replica el almacenamiento. Esta topología no ofrece alta disponibilidad ante
la pérdida de ese nodo ni la eliminación del clúster. Eliminar el PVC o namespace
puede eliminar sus datos según la política de reclamación. No hacerlo para una
prueba de reinicio.

## 6. Prueba de carga y HPA

Comprobar primero que Metrics Server entrega datos:

```bash
kubectl --context "$KUBE_CONTEXT" -n "$NAMESPACE" top pods
kubectl --context "$KUBE_CONTEXT" -n "$NAMESPACE" describe hpa django
```

Ejecutar la carga desde una terminal:

```bash
python3 scripts/k8s-load.py --seconds 120 --concurrency 8
```

En otra terminal, observar HPA y Pods:

```bash
kubectl --context "$KUBE_CONTEXT" -n "$NAMESPACE" get hpa django --watch
kubectl --context "$KUBE_CONTEXT" -n "$NAMESPACE" get pods -o wide --watch
```

El script usa solo la biblioteca estándar, envía GET a `/health/live/` a través
de Ingress y produce un resumen JSON de peticiones, errores, latencia p95 y
peticiones por segundo; `error_types` desglosa excepciones como `TimeoutError`.
Termina con código 1 si hubo errores HTTP o de conexión, aunque el HPA haya
escalado correctamente. `--seconds` admite hasta 600 y `--concurrency` hasta 64.
Si Docker Desktop se satura, reducir la concurrencia y repetir la medición; no
se garantiza una ejecución sin errores bajo cualquier carga.

La prueba por defecto demuestra tráfico HTTP y la reacción del HPA: no es un
benchmark de la lógica de negocio ni de PostgreSQL. Para generar trabajo
adicional de base se puede indicar
`--url http://127.0.0.1:8080/api/users/`; tampoco sustituye una evaluación de
capacidad con datos y patrones de uso representativos.

La utilización objetivo es 60 % del request de `100m`: aproximadamente `60m` de
CPU por Pod. Si la CPU media lo supera de forma sostenida, el HPA puede aumentar
las réplicas desde dos hasta cuatro, sujeto a capacidad y métricas. No se verifica
escalamiento automático ejecutando `kubectl scale deployment`: debe observarse
el cambio solicitado por el HPA y sus eventos.

Al terminar la carga, observar la reducción; tiene una ventana de estabilización
de 60 segundos y el ciclo de métricas/control añade demora. La reacción no es
instantánea y depende del hardware. Los nodos de K3d comparten los recursos
físicos del mismo Mac.

Reaplicar un Deployment que declara `replicas: 2` puede restablecer ese número
temporalmente antes de que vuelva a actuar el HPA. Evitar reaplicar el overlay
durante la medición de carga. Para un reinicio de la misma versión, usar
`kubectl rollout restart deployment/django`.

## 7. Simulación de fallos y recuperación

### Pérdida de un Pod Django

Con las dos réplicas listas, eliminar una y observar cómo el Deployment la
reemplaza:

```bash
DEVSU_WEB_POD="$(kubectl --context "$KUBE_CONTEXT" -n "$NAMESPACE" get pods \
  -l 'app.kubernetes.io/name=django,app.kubernetes.io/component=web' \
  -o 'jsonpath={.items[0].metadata.name}')"
kubectl --context "$KUBE_CONTEXT" -n "$NAMESPACE" delete pod "$DEVSU_WEB_POD"
kubectl --context "$KUBE_CONTEXT" -n "$NAMESPACE" get pods -o wide --watch
```

Esperar a que se recupere el número de réplicas Ready y consultar Ingress durante
la prueba. La réplica que permanece lista puede seguir atendiendo tráfico. El
PDB protege operaciones voluntarias mediante la API de Eviction, como un drain;
no bloquea `kubectl delete pod`, ni evita pérdidas de nodo o fallos inesperados.

### Indisponibilidad de PostgreSQL

Elegir un Pod web y abrir un acceso directo en una terminal. Así se pueden
observar las probes aunque el Service retire los endpoints no listos:

```bash
DEVSU_WEB_POD="$(kubectl --context "$KUBE_CONTEXT" -n "$NAMESPACE" get pods \
  -l 'app.kubernetes.io/name=django,app.kubernetes.io/component=web' \
  -o 'jsonpath={.items[0].metadata.name}')"
kubectl --context "$KUBE_CONTEXT" -n "$NAMESPACE" port-forward \
  "pod/$DEVSU_WEB_POD" 18000:8000
```

En otra terminal, detener la réplica PostgreSQL y esperar el cambio de readiness:

```bash
kubectl --context "$KUBE_CONTEXT" -n "$NAMESPACE" scale statefulset/postgres --replicas=0
kubectl --context "$KUBE_CONTEXT" -n "$NAMESPACE" wait \
  --for=condition=Ready=false pod \
  -l 'app.kubernetes.io/name=django,app.kubernetes.io/component=web' --timeout=90s

curl -i http://127.0.0.1:18000/health/live/
curl -i http://127.0.0.1:18000/health/ready/
curl -i -H 'Host: devsu.local' http://127.0.0.1:8080/health/live/
```

Se espera `200` en liveness directa, `503` en readiness directa y `503` desde
Ingress cuando no quedan endpoints Ready. La consulta de liveness por Ingress
también falla en ese momento porque Traefik no tiene un backend disponible; no
significa que el proceso Django haya dejado de estar vivo.

Recuperar siempre PostgreSQL al terminar:

```bash
kubectl --context "$KUBE_CONTEXT" -n "$NAMESPACE" scale statefulset/postgres --replicas=1
kubectl --context "$KUBE_CONTEXT" -n "$NAMESPACE" rollout status \
  statefulset/postgres --timeout=180s
kubectl --context "$KUBE_CONTEXT" -n "$NAMESPACE" wait \
  --for=condition=Ready pod \
  -l 'app.kubernetes.io/name=django,app.kubernetes.io/component=web' --timeout=180s
curl -i -H 'Host: devsu.local' http://127.0.0.1:8080/health/ready/
```

Cerrar el port-forward con Ctrl+C. El PVC no se borra al escalar PostgreSQL a
cero. No drenar el nodo que posee el volumen local como si existiera replicación
automática de la base; esa recuperación queda fuera de esta topología.

## Diagnóstico, resultados y parada

```bash
kubectl --context "$KUBE_CONTEXT" -n "$NAMESPACE" get events --sort-by=.lastTimestamp
kubectl --context "$KUBE_CONTEXT" -n "$NAMESPACE" describe deployment django
kubectl --context "$KUBE_CONTEXT" -n "$NAMESPACE" describe statefulset postgres
kubectl --context "$KUBE_CONTEXT" -n "$NAMESPACE" logs deployment/django --tail=100
kubectl --context "$KUBE_CONTEXT" -n "$NAMESPACE" logs postgres-0 --tail=100
```

Los resultados observados, las métricas y las evidencias se documentan en
[`../docs/k8s-evidence/README.md`](../docs/k8s-evidence/README.md). Las secciones de
pruebas anteriores describen procedimientos y resultados esperados; no sustituyen
las evidencias de ejecución.

Para detener temporalmente el clúster sin eliminar sus contenedores ni el volumen:

```bash
k3d cluster stop devops-demo
# Para continuar más tarde:
k3d cluster start devops-demo
```

Eliminar el clúster es una operación diferente y puede perder los datos locales.
No forma parte de las pruebas de recuperación anteriores.
