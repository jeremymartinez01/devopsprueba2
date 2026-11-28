# Resultados de la validación de CD

Validación realizada el 27 de noviembre de 2026 (America/Guayaquil). Los
resultados Kubernetes de este documento corresponden **únicamente al laboratorio
local K3d ARM64**, no a Oracle Cloud ni a un workflow ejecutado en GitHub.

## Alcance real

Se ejecutó el controlador real **ArgoCD Core v3.6.3** en un namespace temporal,
con repo-server, Redis y ApplicationSet controller, sobre el K3s existente. Se
usó un repositorio Git temporal servido mediante Git daemon privado dentro del
repo-server, sin puertos publicados y sin pushes al repositorio GitHub del usuario.
Los manifests cloud se copiaron al fixture cambiando únicamente namespace,
hostname e imagen de laboratorio. Los Secrets fueron efímeros, generados en
memoria y enviados directamente al namespace de prueba.

La instalación OCI completa no-HA, su interfaz administrativa y el acceso GHCR
productivo no se probaron sobre una VM real. No se ejecutó Terraform apply ni se
aprovisionaron recursos OCI, gratuitos o de pago.

## Resultados

| Prueba | Resultado observado | Evidencia |
| --- | --- | --- |
| Primera sincronización de recursos | PostgreSQL inicializado, migraciones completadas, Django disponible y PostSync correcto; Synced/Healthy/Succeeded. | [Estado ArgoCD](cd-evidence/first-sync-status.json) |
| Migración fallida deliberadamente | Hook Failed; plantilla y generación del Deployment anterior sin cambios; dos réplicas disponibles; PostSync no ejecutado. | [Fallo controlado](cd-evidence/failed-migration.json) |
| Exclusión de migraciones concurrentes | Una sesión retenía el advisory lock y la sesión del hook esperaba; `pg_locks` mostró un titular y un solicitante. | [Bloqueo](cd-evidence/migration-lock.json) |
| Corrección y actualización | Nueva plantilla aplicada; mínimo dos réplicas actualizadas/Ready/Available; smoke correcto; mismo PVC UID y mismo usuario. | [Persistencia](cd-evidence/update-persistence.json) |
| Réplicas del HPA | Manifiesto Django con 2, HPA del fixture con mínimo 3 y Deployment vivo con 3 disponibles; ArgoCD permaneció Synced/Healthy. | [HPA](cd-evidence/hpa-respect.json) |
| Rollback mediante Git | Cambio de referencia de imagen, `git revert` y sincronización automática; referencia anterior restaurada, tres réplicas disponibles, PVC y dato conservados. | [Rollback](cd-evidence/git-rollback.json) |
| Self Heal | Un cambio manual en el ConfigMap volvió al valor de Git sin modificar la revisión Git. | [Self Heal](cd-evidence/self-heal.json) |
| Estado final del laboratorio | Synced/Healthy/Succeeded, con hook PostSync Succeeded registrado por ArgoCD. | [Estado final](cd-evidence/final-lab-status.json) |
| Conservación del entorno previo | Pods originales conservaron UID y contador de reinicios; archivos de aplicación, Docker y Kubernetes base/local sin cambios. | [Conservación](cd-evidence/existing-components.json) |

Los primeros intentos del fixture requirieron corregir su transporte Git y
alinear su hostname de prueba con Ingress. No eran cambios de configuración
productiva. También se observó ausencia temporal de métricas HPA al crear Pods
nuevos: con reintentos deshabilitados en el fixture el sync se detuvo; con la
política de producción pudo continuar. Esa observación demuestra por qué
`Synced` o `Healthy` aislados no prueban que PostSync terminó correctamente.

Para observar rápidamente el fallo de migración se limitó **solo en el fixture**
el número de reintentos a cero; se restauró la política de producción al recuperar.
El error se inyectó solicitando una app Django inexistente a migrate, sin cambiar
la lógica de negocio del proyecto. La recuperación incluyó un cambio de plantilla
de Pod, por lo que se comprobó un rollout real y no solo una lectura del PVC.

El rollback utilizó **dos aliases de los mismos bytes ARM64 previamente
escaneados**. Demuestra el cambio/reversión de referencia y los hooks, no la
compatibilidad entre dos versiones funcionales diferentes ni un downgrade SQL.
La compatibilidad de una versión anterior con el esquema vigente requiere revisión
antes de cualquier rollback productivo.

## Security Gate y validaciones sin despliegue

La imagen ARM64 exacta usada en el laboratorio pasó Trivy 0.76.2 con la política
seleccionada: **0 HIGH/CRITICAL con corrección disponible** y **53 hallazgos
HIGH/CRITICAL sin corrección**. No se presentan como cero vulnerabilidades.
[Resumen del escaneo](cd-evidence/native-image-gate.json).

También pasaron:

- **15 tests unitarios**: descriptor OCI/digest/plataformas y promoción Git,
  incluyendo procedencia CI, gate, ejecuciones antiguas, idempotencia, carreras y
  rechazo de branch protection.
- **8 tests Terraform con mocks**, sin llamadas OCI ni state remoto.
- Ruff, actionlint de CI/CD/Terraform, compilación de Python embebido y sintaxis
  Bash de scripts/documentación.
- Render Kustomize del overlay cloud, hooks, ArgoCD y local; misma referencia de
  imagen para Django, migraciones y smoke, sin manifiestos Secret productivos.
- El lector de índice OCI se comprobó también sobre un archivo multi-arquitectura
  real de la fase CI anterior, con AMD64, ARM64 y attestations BuildKit.

No se ejecutó un nuevo pipeline CI/CD en GitHub ni se verificaron permisos de
escritura de su GITHUB_TOKEN. Publicar una referencia Git desde el workflow queda
pendiente de subir estos archivos y ejecutar CI en master. Los tests de carreras
no se confunden con un push real al repositorio productivo.

## Limpieza y pendientes

Los namespaces, recursos globales ArgoCD creados para la prueba y aliases Docker
se retiran al terminar. Los datos sintéticos del laboratorio se eliminan; los
Pods y datos del entorno local previo se conservan. La evidencia de limpieza está
en [cleanup.json](cd-evidence/cleanup.json).

Antes de considerar exitoso un despliegue **OCI**, completar el bootstrap
aprobado, Secrets, acceso Git/GHCR y hostname; publicar el primer digest validado,
activar la Application y repetir los controles de revisión, Synced, Healthy,
Succeeded, smoke y persistencia descritos en [CD.md](CD.md). No asumir éxito cloud
por el resultado local.
