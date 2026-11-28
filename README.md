# Prueba DevOps con Django

Utilicé Django, Gunicorn y PostgreSQL para la aplicación; Docker para empaquetarla
y K3d para probar Kubernetes en el Mac. La rama de trabajo es **master**.
Terraform prepara OCI y ArgoCD se encarga del despliegue desde Git.

## Probar en local

Con Docker y el clúster `devops-demo` encendidos, agregar esta entrada a
`/etc/hosts` para abrir la API desde el navegador:

```text
127.0.0.1 devsu.local
```

URL: **http://devsu.local:8080/api/users/**.
Los health checks están en `/health/live/` y `/health/ready/`.
La ruta `/` no tiene una página y devuelve 404.

Sin modificar `/etc/hosts`, verificar desde la terminal:

```bash
curl -H 'Host: devsu.local' http://127.0.0.1:8080/api/users/
curl -H 'Host: devsu.local' http://127.0.0.1:8080/health/ready/
kubectl --context k3d-devops-demo -n devsu-local get pods,hpa,pvc
```

La validación local confirmó tres nodos Ready, dos réplicas de Django, PostgreSQL
con su volumen y acceso por Ingress. El dato de prueba se conservó al recrear el
Pod de PostgreSQL. El HPA escaló de dos a cuatro réplicas y volvió a dos.

**El aprovisionamiento en OCI quedó parcial:** se crearon la VCN, subnet,
Internet Gateway, Route Table y Security List. Terraform guardó esos recursos
en el estado remoto del bucket privado de Object Storage. Las
[capturas de Terraform](docs/Terraform-IAC-evidence/) muestran el error
`Out of host capacity`: Oracle no tenía capacidad disponible para crear la
instancia ARM `VM.Standard.A1.Flex` en Bogotá. La instancia y el despliegue
de producción siguen pendientes; todavía no hay una URL pública de la aplicación.

## CI/CD

- **CI (`ci.yml`):** valida dependencias, compileall, Ruff, pruebas con PostgreSQL
  y cobertura mínima del 90 %. Construye AMD64 y ARM64 y analiza ambas con Trivy.
  Bloquea vulnerabilidades HIGH/CRITICAL con corrección disponible; reporta también
  las que aún no tienen parche. Solo publica en GHCR desde `master`, tras aprobar
  las validaciones, con el SHA del commit y su digest.
- **CD (`cd.yml`):** espera un CI exitoso en `master` y actualiza el digest en
  `k8s/overlays/cloud/kustomization.yaml`. Usa `GITHUB_TOKEN` con `contents: write`
  y `actions: read`, sin PAT ni acceso al clúster. Verifica el origen de CI,
  descarta versiones antiguas y evita sobrescribir cambios concurrentes.
- **ArgoCD:** lee el overlay cloud y aplica PostgreSQL, el Job de migraciones y
  después Django. Si falla la migración, detiene la actualización. Auto Sync y
  Self Heal mantienen la configuración; el HPA controla las réplicas.
- **Terraform (`terraform.yml`):** valida y genera un plan. El apply se solicita
  por separado con aprobación, Run ID y SHA-256 del plan revisado.

En GitHub, habilitar escritura de `GITHUB_TOKEN` y permitir el commit del bot en
`master` según las reglas de la rama. CI necesita `packages: write` para GHCR.
Las credenciales OCI pertenecen al Environment `infrastructure`; los Secrets de
Kubernetes se inicializan por el acceso administrativo privado.

Un commit de CD confirma la publicación en Git. Para confirmar el despliegue,
verificar en ArgoCD la revisión esperada, **Synced**, **Healthy**, operación
**Succeeded** y el smoke test PostSync. PostgreSQL y su PVC tienen protecciones
de borrado; siguen necesitando copias de seguridad.

Para rollback, restaurar en el overlay cloud un digest anterior que haya superado
CI, hacer commit y push a `master`. ArgoCD sincronizará esa referencia. Esto no
revierte las migraciones ni recupera automáticamente los datos de PostgreSQL.

## Guías y capturas

| Tema | Documento |
| --- | --- |
| Ejecutar Django, pruebas y Docker Compose | [Aplicación](devsu-demo-devops-python/README.md) |
| Preparar K3d, migraciones y validar Kubernetes | [Kubernetes](k8s/README.md) |
| Bucket, Terraform y estado de OCI | [Infraestructura](infra/README.md) |
| Acceso privado y recuperación | [Administración](infra/ADMIN.md) |
| Crear Secrets e iniciar ArgoCD | [Secrets](infra/SECRETS.md) |

Capturas conservadas: [CI](docs/ci-evidence/EvidenciaCiPipelineCorrecto.png),
[CD](docs/cd-evidence/evidenciaCD.png) y [Terraform](docs/Terraform-IAC-evidence/).

