# Prueba DevOps: Django, OCI y GitOps

Aplicación Django con Gunicorn y PostgreSQL, Docker multi-stage, CI con Ruff,
Coverage y Trivy, Kubernetes con Kustomize, infraestructura OCI Always Free y
Continuous Deployment pull-based mediante ArgoCD. La rama de integración y
producción es **master**.

```mermaid
flowchart LR
  A[Push master] --> B[CI: tests y build]
  B --> C[Trivy AMD64 y ARM64]
  C --> D[GHCR: SHA y digest inmutable]
  D --> E[CD: publica digest en Git]
  E --> F[ArgoCD lee overlay cloud]
  F --> G[PostgreSQL Healthy]
  G --> H[Job único de migraciones]
  H --> I[Django: mínimo dos réplicas]
  I --> J[Smoke PostSync]
```

GitHub Actions no accede por SSH ni por la API Kubernetes. Su CD utiliza solo
GITHUB_TOKEN para publicar en Git el digest exacto de una imagen que superó CI y
el gate de Trivy en ambas arquitecturas. ArgoCD sincroniza ese estado desde el
clúster. Una publicación Git no equivale a un despliegue correcto: comprobar
revision, Synced, Healthy, operación Succeeded y el hook de smoke.
Los Pull Requests ejecutan validaciones sin publicar imágenes ni promover releases.

| Área | Guía |
| --- | --- |
| Aplicación, configuración, tests, Docker y Compose | [README Django](devsu-demo-devops-python/README.md) |
| Kubernetes local | [K3d y Kustomize](k8s/README.md) |
| Terraform, bucket remoto y Cloud-init | [Infraestructura OCI](infra/README.md) |
| CI/CD, permisos, bootstrap, waves y rollback | [Continuous Deployment](docs/CD.md) |
| Acceso administrativo y recuperación | [Administración privada](infra/ADMIN.md) |
| Inicialización de credenciales | [Kubernetes Secrets](infra/SECRETS.md) |
| Resultados del laboratorio CD | [Validación CD](docs/CD-validation.md) |

Workflows independientes:

- `ci.yml`: dependencias, compileall, Ruff, tests PostgreSQL, cobertura, build
  multi-arquitectura y Trivy. Solo publica GHCR en pushes válidos a master.
- `cd.yml`: espera CI exitoso, verifica el descriptor de publicación y actualiza
  únicamente `k8s/overlays/cloud/kustomization.yaml` mediante un commit del bot.
  Rechaza ejecuciones antiguas y no fuerza ni rebasa pushes concurrentes.
- `terraform.yml`: fmt/init/validate/tests y plan/apply separado con aprobación
  explícita del plan. No se ha ejecutado Terraform apply desde esta entrega.

El bootstrap inicial requiere autorización de infraestructura, namespace y
Secrets creados por el canal administrativo privado, una primera publicación CI/CD
con digest validado y activación única de la Application. Después, Auto Sync y
Self Heal gestionan actualizaciones con migraciones y smoke tests. Credenciales
productivas no atraviesan Git ni Terraform ni se transfieren desde Actions.

Namespace y Secrets permanecen fuera de la propiedad de ArgoCD; PostgreSQL y su
PVC tienen protecciones de prune/retención. Esas protecciones no sustituyen backups
ni revierten migraciones. El rollback de aplicación se realiza restaurando un
digest validado en Git, sin ejecutar automáticamente un downgrade de PostgreSQL.

Antes de activar en OCI, revisar los pasos manuales de [CD](docs/CD.md): permisos
y protección de master, acceso al repositorio/imagen, Secrets, host cloud y
bootstrap autorizado. No se aprovisionan recursos de pago ni se afirma éxito de
un despliegue OCI que no se haya verificado.
