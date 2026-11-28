# Verificación real del despliegue local

Pruebas realizadas el 27 de noviembre de 2026 sobre `k3d-devops-demo`, namespace
`devsu-local`. El clúster existente tiene un servidor y dos agentes ARM64; los
nodos comparten la VM de Docker Desktop de aproximadamente 4 GiB. No se crearon
recursos en Oracle Cloud.

La imagen local utilizada es
`devsu-demo:d9b069a154843d1dbf13ab7af6f45c713a200f56`. Se construyó desde el código
existente y se importó, junto con PostgreSQL, en los tres nodos. Esta ejecución
verifica ARM64; la construcción multi-arquitectura pertenece al pipeline existente.
Los comandos reproducibles están en [la guía Kubernetes](../../k8s/README.md).
El render de Kustomize y la validación del servidor pasaron también con un
cliente `kubectl` 1.35.5 descargado temporalmente y verificado mediante SHA-256.

## Resultados funcionales

| Comprobación | Resultado observado | Evidencia |
| --- | --- | --- |
| Migración independiente | Job completado antes de levantar Django. | [Log](migrations.log) |
| Pruebas originales | 32 pruebas correctas contra PostgreSQL del clúster. | [Log](django-tests.log) |
| Ingress y API | Health checks y lectura: 200; creación: 201; duplicado: 400; inexistente: 404. | [HTTP](ingress-checks.json) |
| DNS y Service interno | `http://django:8000/health/ready/` respondió correctamente desde un Pod web. | Verificado durante el despliegue. |
| Rolling update | 139 consultas, todas 200; estrategia `maxUnavailable: 0`, `maxSurge: 1`. | [Resultado](rolling-update.json) |
| Persistencia | Recreación de PostgreSQL con Pod UID diferente, mismo PVC UID y usuario de prueba conservado. | [Resultado](persistence.json) |
| Caída de PostgreSQL | Liveness directa 200, readiness directa 503, cero Pods web Ready, Ingress 503 y sin reinicios de Django. Recuperó 200 al restaurar PostgreSQL. | [Resultado](database-outage.json) |
| PDB | Primer desalojo aceptado; segundo simultáneo rechazado con `TooManyRequests` por el presupuesto. | [Resultado](pdb-eviction.json) |
| Compatibilidad con un nodo | Dos réplicas Ready juntas en el mismo nodo. 153 consultas HTTP sin errores durante los dos rollouts. Restricción temporal retirada. | [Resultado](single-node-compatibility.json) |
| Pérdida de un Pod Django | Reemplazo automático y vuelta a dos réplicas Ready; 66 consultas HTTP sin errores. | [Resultado](django-pod-failure.json) |

Las pruebas Django se ejecutaron desde el entorno de desarrollo mediante un
port-forward temporal, creando y destruyendo una base de pruebas independiente.
La imagen productiva excluye los archivos de pruebas. No se modificaron el código
Python original ni el `.env` existente.

La prueba de convivencia restringió temporalmente **solo el Deployment Django** a
un nodo; no se drenaron nodos ni se modificaron otros workloads. Demuestra que la
anti-affinity preferente permite esa colocación; el clúster utilizado sigue
teniendo tres nodos.

## Carga y escalamiento horizontal

Ambas cargas atravesaron Traefik e Ingress hacia `/health/live/`. Se observó el
HPA aumentar de **2 a 4 réplicas y volver a 2** sin cambiar manualmente sus límites
ni escalar el Deployment. El objetivo es 60 % del request de CPU de `100m`,
aproximadamente `60m` por Pod. La reducción incluye estabilización y demora de las
métricas.

| Medición | Carga inicial | Repetición |
| --- | --- | --- |
| Clientes concurrentes | 16 | 8 |
| Duración medida | 121,01 s | 121,73 s |
| Solicitudes | 140.675 | 143.250 |
| HTTP 200 | 140.662 | 143.245 |
| Errores de conexión | 13 | 5 (`TimeoutError`) |
| Porcentaje de errores | 0,0092 % | 0,0035 % |
| Latencia p95 | 27,17 ms | 7,08 ms |
| Réplicas observadas | 2 → 4 → 2 | 2 → 4 → 2 |

La primera carga produjo fallos de probes y un reinicio de contenedor. También
se observó un `WORKER TIMEOUT` de Gunicorn. Se amplió la tolerancia de liveness de
2 s / 3 fallos a 5 s / 6 fallos para evitar reinicios ante pausas transitorias.
En la repetición no hubo reinicios de contenedores. Los cinco timeouts permanecen
registrados: la prueba de estrés no pasó el criterio de cero errores y el script
devuelve código 1 cuando detecta cualquiera. No se han ocultado mediante reintentos.

Las ejecuciones cambiaron tanto la probe como la concurrencia; no permiten
atribuir la diferencia de errores a una única causa. Estas cifras son una
observación del entorno local, no una garantía de capacidad ni un benchmark del
negocio o de PostgreSQL. Para pruebas más suaves, reducir la concurrencia; para
medir consultas del negocio, utilizar `--url` con `/api/users/`.

Evidencia de carga y métricas:

- Inicial: [resumen HTTP](hpa-load.json) e [historial HPA](hpa-history.json).
- Repetición: [resumen HTTP](hpa-load-after.json), [historial HPA](hpa-history-after.json)
  y [resultado conjunto](hpa-result-after.json).
- [Estado final del despliegue](final-state.json).

## Estado y límites

Se dejan Django con dos réplicas Ready, PostgreSQL con una y el PVC conservado.
Los Secrets se crearon desde un archivo privado fuera del repositorio; las
evidencias no contienen sus valores ni objetos Secret exportados.

PostgreSQL y el almacenamiento local tienen una sola copia. Reiniciar un Pod no
demuestra tolerancia a la pérdida del nodo, del volumen o del clúster. El acceso
local usa HTTP y la cuenta PostgreSQL de inicialización; TLS, privilegios de base
más restrictivos y despliegue productivo quedan pendientes de su fase. Terraform
no está implementado.
