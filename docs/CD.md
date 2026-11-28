# Continuous Deployment con ArgoCD y GitOps

La rama autorizada de este repositorio es **`master`**. CI conserva las pruebas,
Coverage, construcción multi-arquitectura y el Security Gate de Trivy. CD publica
una referencia validada en Git; ArgoCD realiza el despliegue desde dentro de K3s.
GitHub Actions no entra por SSH ni se conecta a la API Kubernetes o a ArgoCD.

Esta entrega no ejecuta Terraform apply ni aprovisiona recursos OCI. Una ejecución
correcta del workflow CD **no demuestra** un despliegue correcto en Kubernetes.
Las comprobaciones reales se describen más abajo y deben hacerse contra el
clúster autorizado, sin confundirlas con el render o las pruebas locales.

## Flujo de una versión

```text
Push de código a master
  → CI: dependencias, compileall, Ruff, Django/PostgreSQL, Coverage
  → Docker Build linux/amd64 + linux/arm64
  → Trivy para ambas arquitecturas
  → Publicación del mismo índice escaneado en GHCR
  → Artefacto release-<run_id>-<attempt>/release.json
  → CD: verifica procedencia, publicación y Security Gate
  → Commit de una sola referencia de imagen en master
  → ArgoCD observa ese commit
  → PostgreSQL disponible → migración → rolling update Django
  → PostSync smoke → comprobación Synced / Healthy / Succeeded
```

El tag GHCR usa el SHA completo del commit de aplicación validado. El overlay
cloud pasa a utilizar el **digest del índice multi-arquitectura**, por ejemplo
`ghcr.io/jeremymartinez01/devopsprueba2@sha256:...`. Deployment, migración y smoke
reciben la misma imagen mediante una única transformación Kustomize. El índice
incluye AMD64 y ARM64; containerd selecciona el manifiesto ARM64 en OCI A1.

`scripts/ci-release.py` calcula y valida el índice OCI. CI compara la publicación
con ese digest y genera un descriptor que contiene repo, commit, imagen, digest,
plataformas, run/attempt y resultado del gate. Si un tag de commit ya existe con
un digest diferente al índice recién construido y escaneado, CI falla en vez de
sobrescribirlo o declarar validada una imagen distinta. Crear un nuevo commit
para una nueva construcción; no reutilizar tags.

La política Trivy permanece: bloquear HIGH/CRITICAL con corrección disponible y
conservar también el reporte de vulnerabilidades sin parche. Una arquitectura
que no supere el gate impide publicar la versión y generar su descriptor CD.

## Workflow CD y permisos

`.github/workflows/cd.yml` utiliza `workflow_run` después de CI. Acepta únicamente
un push exitoso de `master` del repositorio original. El helper
`scripts/gitops-promote.py` verifica también el identificador del workflow CI,
sus jobs de pruebas/build/publicación y el paso Trivy, además de los metadatos
del descriptor. El artefacto se trata como datos, nunca como código ejecutable.

El job usa GITHUB_TOKEN con `contents: write` para publicar el cambio y
`actions: read` para comprobar el CI y descargar su descriptor. No necesita PAT,
Secret de producción, clave SSH, kubeconfig ni token ArgoCD. El workflow CI
mantiene `packages: write` únicamente donde publica GHCR.

La promoción modifica **solo**
`k8s/overlays/cloud/kustomization.yaml`: sustituye `newTag` por `digest` sin tocar
el resto de configuración. La cola `gitops-cloud` evita promociones simultáneas,
pero no se supone orden FIFO. Antes de escribir se exige que el HEAD remoto sea
el commit validado. Se vuelve a comprobar antes del push y nunca se usa force,
rebase ni un reintento sobre otro HEAD. Una versión vieja no atraviesa un commit
nuevo ni un rollback manual.

El resumen CD diferencia estos resultados:

| Estado | Significado |
| --- | --- |
| `git-published` | Se publicó el commit GitOps; falta comprobar Kubernetes. |
| `already-published` | La referencia ya estaba publicada; la repetición es idempotente. |
| `superseded` | Master avanzó; esa ejecución no modifica la versión vigente. |

Los pushes de GITHUB_TOKEN no vuelven a disparar CI automáticamente. CI además
excluye los cambios limitados al archivo de referencia cloud: una promoción o
rollback de digest no construye otra imagen ni crea un bucle.

En GitHub, autorizar el permiso de escritura del workflow cuando la política de
la organización lo permita. Las protecciones de `master` siguen aplicando:
GITHUB_TOKEN no evita automáticamente reglas que exijan PR/checks o prohíban
pushes directos. Configurar una política aprobada para esta actualización del bot;
si el push está prohibido, CD falla sin modificar protecciones, añadir un PAT ni
forzar la rama. El workflow CD debe estar presente en la rama predeterminada.

Si un StatefulSet PostgreSQL ya existe desde una fase anterior, revisar cambios
inmutables de `volumeClaimTemplates` antes de adoptarlo. No añadir `Replace=true`
ni forzar su recreación para resolver un error de validación. Conservar PVC y
backups y planificar cualquier adopción/recreación mediante una operación de
mantenimiento explícitamente aprobada.

## Bootstrap de producción

1. Revisar y aprovisionar la infraestructura mediante el procedimiento autorizado
   de [infra/README.md](../infra/README.md). No ejecutar un apply adicional como
   parte de este documento sin autorización.
2. Cloud-init instala K3s/ArgoCD y el AppProject, pero **no crea la Application**.
   Conserva su manifiesto en `/opt/devsu/gitops/application.yaml` para la activación
   administrativa. Así no se agotan retries esperando credenciales inexistentes.
3. Usar [ADMIN.md](../infra/ADMIN.md) para acceso administrativo temporal `/32` y
   túneles locales, manteniendo SSH cerrado por defecto. No abrir 6443, 5432 ni un
   Ingress de administración ArgoCD.
4. Crear el namespace `devsu-cloud` y los Secrets mediante
   [SECRETS.md](../infra/SECRETS.md). Namespace y Secrets están fuera de la
   Application; esta no puede crearlos ni eliminarlos. Completar lectura Git si
   el repo es privado y `imagePullSecret` si GHCR requiere autenticación.
5. Configurar un hostname real en Ingress/ALLOWED_HOSTS. El valor
   `devsu.example.test` es solo un ejemplo.
6. Publicar los cambios en `master` y esperar un CI/CD correcto. Comprobar que el
   primer commit GitOps usa el digest efectivamente publicado y validado; no
   activar la Application con un tag inicial cuya publicación no esté demostrada.
7. Desde la conexión privada del administrador, aplicar una sola vez el
   AppProject y la Application actualizados. Las versiones posteriores serán
   pull-based y automáticas.

Antes de activar, desde un checkout actualizado con el commit GitOps revisado:

```bash
git fetch origin master
git switch master
git pull --ff-only origin master
git log -1 --oneline HEAD
kubectl kustomize k8s/overlays/cloud |
  rg 'image: ghcr.io/jeremymartinez01/devopsprueba2@sha256:'
```

Verificar que las referencias Django/migración/smoke sean iguales. El Job de
PostgreSQL utiliza su propia imagen fija. Con el kubeconfig cloud privado y su
túnel ya preparados, activar:

```bash
kubectl --kubeconfig "$HOME/.config/devsu/kubeconfig-cloud" \
  --context devsu-cloud apply -k k8s/argocd
```

Ese comando es una operación administrativa futura, no se ejecuta desde Actions.
Usar el manifiesto actualizado del checkout; una copia guardada en la VM podría
ser anterior a cambios GitOps posteriores a su primer arranque. Al terminar la
administración, cerrar túneles y retirar cualquier apertura SSH temporal.

### Secrets iniciales

Reutilizar `scripts/k8s-secrets.sh` con archivo privado `0600` fuera del repo,
namespace/contexto cloud explícitos y server-side apply por stdin. El mecanismo
es reproducible sin generar YAML con contraseñas dentro de Git ni anotaciones
client-side que las dupliquen. Conservar los valores al repetirlo: regenerar una
contraseña no actualiza el rol de una base PostgreSQL ya inicializada.

Los Secrets de GitHub `production` no se transfieren desde este workflow: no hay
una conexión privada de Actions al clúster ni un mecanismo instalado para esa
transferencia. Si sus valores productivos ya existen, el operador autorizado
puede introducir esos mismos valores en su archivo privado usando el origen
seguro del que dispone. No son recuperables en texto plano desde la API normal
de Secrets GitHub. No añadir una transferencia por SSH, tokens dentro de URLs ni
Secret Base64 al repositorio para resolverlo.

ArgoCD prohíbe gestionar Secret desde el AppProject. Las cargas los consumen por
referencia. Credenciales de repositorio/GHCR y el password administrativo ArgoCD
se gestionan directamente en Kubernetes por acceso privado, fuera de Terraform,
Cloud-init y logs. La cuenta administrativa del clúster sigue siendo privilegiada;
proteger tanto esa cuenta como el repositorio y las copias de seguridad.

## Orden de sincronización y migraciones

Namespace y Secrets deben existir antes de activar la Application. El
AppProject solo permite `devsu-cloud`, este repositorio y el clúster local de
ArgoCD; no permite recursos cluster-scoped ni destino `argocd`.

| Fase / wave | Recursos y condición |
| --- | --- |
| Sync `-20` | ConfigMap, Service PostgreSQL y permisos limitados del smoke. |
| Sync `-10` | StatefulSet PostgreSQL; debe llegar a Healthy. |
| Sync `0` | Hook `devsu-migrate`; debe terminar correctamente. |
| Sync `10` | Django, Service web, Ingress, HPA y PDB. |
| PostSync `20` | Hook `devsu-smoke`, después de que todo esté Healthy. |

Las migraciones son un hook **Sync**, no PreSync: en el primer despliegue
PostgreSQL todavía no existiría durante PreSync. Si falta un Secret o falla la
base, PostgreSQL no queda listo y ArgoCD no alcanza el hook ni el Deployment web.
En actualizaciones, la nueva imagen de Django no se despliega hasta que pase la
migración. Se requiere compatibilidad de esquema con la versión que sigue
atendiendo tráfico durante ese intervalo; preferir cambios expand/contract.

Se reutiliza el Job original con una réplica, backoff cero y un deadline limitado.
Una sesión PostgreSQL adquiere un advisory lock de proyecto para serializar las
migraciones incluso frente a otra ejecución del mismo mecanismo. El lock se
mantiene durante toda la llamada Django y se libera al finalizar/cerrar sesión.
Las réplicas Gunicorn no ejecutan migraciones. Otros operadores deben utilizar
este mismo mecanismo; un comando SQL/migrate externo que ignore el lock no queda
serializado por él.

`BeforeHookCreation,HookSucceeded` limpia un hook previo antes del siguiente y
retira el exitoso. Un Job fallido se conserva para diagnóstico hasta la siguiente
ejecución; se elimina el TTL heredado para que Kubernetes no borre la evidencia
antes de que ArgoCD observe el resultado. Un fallo impide avanzar a Django.
La Application reintenta hasta tres veces con backoff y puede refrescar revisión.
No usar selective sync: puede omitir los hooks.

HPA mantiene entre dos y cuatro réplicas. ArgoCD ignora `/spec/replicas` para
Deployment Django y utiliza `RespectIgnoreDifferences=true`: el primer despliegue
crea dos réplicas y las sincronizaciones siguientes respetan al HPA.

## Prune y persistencia

Auto Sync, Self Heal y Prune están habilitados, con `allowEmpty=false` y prune al
final. PostgreSQL exige confirmación para pruning y no se borra al eliminar la
Application; sus PVC tienen política Retain tanto al escalar como al eliminar el
StatefulSet. El namespace y los Secrets no son propiedad GitOps. La Application
no incorpora un finalizer destructivo.

Una protección de pruning puede mantener OutOfSync si Git intenta retirar un
recurso persistente: revisar el cambio en vez de aprobar a ciegas. Estas medidas
no sustituyen backups ni protegen frente a `kubectl delete namespace/pvc`, pérdida
del boot volume o destrucción de la VM. Una sola instancia no es HA.

## Verificar publicación y despliegue real

Guardar el commit GitOps publicado por CD y verificar esa revisión concreta en
ArgoCD. El commit GitOps es diferente del SHA de código de aplicación, aunque su
imagen se vincula al SHA de CI y al digest del índice.

```bash
kubectl --kubeconfig "$HOME/.config/devsu/kubeconfig-cloud" \
  --context devsu-cloud -n argocd get application devsu \
  -o 'jsonpath={.status.sync.status}{" "}{.status.health.status}{" "}{.status.operationState.phase}{"\n"}{.status.sync.revision}{"\n"}{.status.operationState.syncResult.revision}{"\n"}'
kubectl --kubeconfig "$HOME/.config/devsu/kubeconfig-cloud" \
  --context devsu-cloud -n devsu-cloud get deployment,sts,pods,hpa,pvc
```

Confirmar **Synced**, **Healthy**, operación **Succeeded**, y ambas revisiones
iguales al commit GitOps esperado. Confirmar al menos dos réplicas Django
actualizadas, Ready y Available, PostgreSQL listo y PVC Bound. El imageID de un
Pod puede mostrar el digest del manifiesto ARM64; no tiene por qué coincidir con
el digest del índice multi-arquitectura en Deployment.

El smoke consulta `/health/live/`, `/health/ready/` y `/api/users/`; comprueba el
Service, el Ingress Traefik interno y dos réplicas disponibles/actualizadas. Su
ServiceAccount solo puede GET del Deployment Django, sin leer Secrets. Si falla,
la operación ArgoCD termina fallida; no se declara exitoso el despliegue.

Un smoke exitoso se elimina por la política del hook. Verificar entonces su
resultado registrado por ArgoCD, no exigir que el Job todavía exista:

```bash
kubectl --kubeconfig "$HOME/.config/devsu/kubeconfig-cloud" \
  --context devsu-cloud -n argocd get application devsu \
  -o 'jsonpath={range .status.operationState.syncResult.resources[?(@.name=="devsu-smoke")]}{.hookType}{" "}{.hookPhase}{"\n"}{end}'
```

Debe aparecer `PostSync Succeeded` para la misma operación/revisión anterior.
Los Jobs fallidos permiten consultar logs privados mientras se diagnostica:

```bash
kubectl --kubeconfig "$HOME/.config/devsu/kubeconfig-cloud" \
  --context devsu-cloud -n devsu-cloud logs job/devsu-migrate
kubectl --kubeconfig "$HOME/.config/devsu/kubeconfig-cloud" \
  --context devsu-cloud -n devsu-cloud logs job/devsu-smoke
```

Tras una actualización, comprobar que el UID del PVC siga siendo el mismo y que
un registro de prueba conocido continúe accesible. Para validar persistencia se
debe consultar el dato antes y después; un PVC Bound por sí solo no lo demuestra.
Las llamadas de smoke no modifican usuarios ni sustituyen esa prueba de datos.

## Rollback mediante Git

Revertir la referencia Git a un digest que ya haya pasado CI/Trivy. Obtenerlo de
una promoción anterior y verificar su run CI, commit y disponibilidad en GHCR.
No reconstruirlo, retaggearlo ni usar una imagen elegida sin evidencia del gate.

Si el último cambio fue el commit de promoción que solo modifica la imagen:

Antes de revertir, comprobar que la referencia anterior sea un **digest validado**.
La primera promoción puede partir del tag de ejemplo del bootstrap; no revertir
a ese placeholder ni asumir que siempre existe una versión anterior desplegable.
Si no hay una referencia anterior aprobada, preparar una corrección hacia delante.

```bash
git fetch origin master
git switch master
git pull --ff-only origin master
git show --stat COMMIT_PROMOCION_A_REVERTIR
git revert COMMIT_PROMOCION_A_REVERTIR
git show --stat HEAD
git push origin master
```

Si hay cambios posteriores o conflictos, resolver únicamente el campo digest en
el archivo vigente usando la referencia anterior validada; no restaurar una
versión antigua completa del overlay que retire protecciones o nuevos recursos.
Revisar el diff y publicar un commit normal, sin force push.

CI no reconstruye cuando el único archivo cambiado es esa referencia. ArgoCD
observará el nuevo commit de rollback y ejecutará la misma secuencia de hooks y
smoke. Una ejecución CI antigua no puede sobrescribir ese HEAD. Evitar rollback
imperativo de ArgoCD o `kubectl rollout undo`, porque Self Heal volvería a Git.

**Revertir Django no revierte automáticamente PostgreSQL ni sus migraciones.**
El hook solo ejecuta migraciones pendientes hacia delante. Una versión anterior
de la aplicación debe ser compatible con el esquema actual. Si no lo es,
preparar una corrección hacia delante o un procedimiento explícito y respaldado
de recuperación de base durante mantenimiento; no automatizar un downgrade SQL.
Verificar de nuevo revisión, Synced, Healthy, Succeeded, smoke y datos.

## Referencias oficiales

- [ArgoCD: fases, waves y hooks](https://argo-cd.readthedocs.io/en/stable/user-guide/sync-waves/).
- [ArgoCD: protección de borrado y respeto al HPA](https://argo-cd.readthedocs.io/en/stable/user-guide/sync-options/).
- [Kubernetes: retención de PVC StatefulSet](https://kubernetes.io/docs/concepts/workloads/controllers/statefulset/).
- [GitHub: workflow_run y su contexto de seguridad](https://docs.github.com/en/actions/reference/workflows-and-actions/events-that-trigger-workflows#workflow_run).
- [GitHub: disparadores y GITHUB_TOKEN](https://docs.github.com/en/actions/how-tos/write-workflows/choose-when-workflows-run/trigger-a-workflow).
