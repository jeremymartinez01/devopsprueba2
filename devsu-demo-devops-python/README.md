# Demo DevOps Python

API de usuarios construida con Django y Django REST Framework. Incluye ejecución
local, contenedores con Gunicorn y PostgreSQL, e integración continua con GitHub
Actions.

## Requisitos

- Python 3.11 o superior, en una versión compatible con Django 5.2. Usar el último
  parche disponible de Python; la validación local se realizó con Python 3.11.7.
- SQLite incluido con Python para desarrollo, o PostgreSQL 15 o superior en una
  versión que todavía reciba soporte del proyecto PostgreSQL. La integración se
  validó con PostgreSQL 18.6.

Desde la raíz del repositorio, entrar a la aplicación y preparar el entorno:

```bash
cd devsu-demo-devops-python
python3.11 -m venv .venv
source .venv/bin/activate
python -m pip install -r requirements-dev.txt
```

`requirements.txt` contiene únicamente dependencias productivas.
`requirements-dev.txt` incluye las productivas y agrega Ruff y Coverage.py.
En un entorno de ejecución basta instalar `requirements.txt`.

## Variables de entorno

Las variables del proceso tienen prioridad sobre `.env`. El archivo `.env` es
opcional cuando el entorno ya proporciona los valores; no se modifica al arrancar.

Para crear una configuración local sin sobrescribir un archivo existente:

```bash
if [ ! -f .env ]; then cp .env.example .env; fi
python -c 'import secrets; print(secrets.token_urlsafe(64))'
```

Copiar la clave generada en `DJANGO_SECRET_KEY` dentro de `.env`, entre comillas
simples. El ejemplo deja ese valor vacío deliberadamente: la aplicación rechaza
una clave ausente o vacía. No reutilizar claves entre entornos ni versionar `.env`.

| Variable | Valor predeterminado | Uso |
| --- | --- | --- |
| `DJANGO_SECRET_KEY` | Obligatoria, sin valor predeterminado | Configura `SECRET_KEY`. |
| `DJANGO_DEBUG` | `False` | Configura `DEBUG` como booleano; activar solo en desarrollo. |
| `DJANGO_ALLOWED_HOSTS` | `localhost,127.0.0.1,[::1]` | Configura `ALLOWED_HOSTS`; lista separada por comas, sin esquema ni puerto. |
| `DATABASE_URL` | Vacía | Selecciona PostgreSQL o SQLite; tiene prioridad sobre `DATABASE_NAME`. |
| `DATABASE_NAME` | `db.sqlite3` | Ruta SQLite cuando `DATABASE_URL` está vacía; relativa a `manage.py` o absoluta. |
| `DATABASE_CONN_MAX_AGE` | `0` | Segundos de reutilización de conexión; `0` cierra al terminar cada solicitud. |
| `DATABASE_CONNECT_TIMEOUT` | `5` | Tiempo máximo para establecer una conexión PostgreSQL, en segundos; prevalece sobre `connect_timeout` en la URL. |

Los hosts de producción deben configurarse explícitamente. Las conexiones
reutilizadas se comprueban antes de usarse; un despliegue WSGI puede establecer
`DATABASE_CONN_MAX_AGE=60` según sus recursos. El timeout de conexión no establece
un límite de duración para las consultas SQL.

### SQLite local

El `.env` original sigue funcionando: conserva `DJANGO_SECRET_KEY` y
`DATABASE_NAME`. No hace falta instalar un servidor de base de datos.

```dotenv
DATABASE_URL=
DATABASE_NAME=db.sqlite3
```

También se aceptan `sqlite:///local.sqlite3`, `sqlite:////ruta/absoluta/db.sqlite3`
y `sqlite:///:memory:`. Las rutas relativas se resuelven desde `manage.py`.

### PostgreSQL

Crear previamente la base y un usuario con permisos sobre ella. Reemplazar los
marcadores siguientes; no son credenciales reales:

```dotenv
DATABASE_URL=postgresql://APP_USER:REPLACE_ME@127.0.0.1:5432/APP_DATABASE
```

Codificar los caracteres especiales del usuario o contraseña según el formato
URL; por ejemplo, `@` se representa como `%40`. Se conservan opciones de la URL
como `?sslmode=require`. SQLite no se utiliza como respaldo si PostgreSQL falla.

`psycopg[binary]` incluye el controlador y libpq, sin compilación local, con
soporte para macOS ARM64 y Linux ARM64. Sus bibliotecas embebidas se actualizan
al actualizar el paquete. La documentación recomienda evaluar `psycopg[c]` para
producción cuando se disponga de compiladores y bibliotecas del sistema; esa
selección se podrá revisar al preparar la imagen de ejecución.

## Migraciones y ejecución

Las migraciones originales ya están incluidas. No ejecutar `makemigrations`
para un arranque normal:

```bash
python manage.py migrate
python manage.py runserver 127.0.0.1:8000
```

Abrir <http://127.0.0.1:8000/api/>. `runserver` se utiliza para desarrollo.
Para ejecutar la aplicación mediante Gunicorn, detener primero `runserver`:

```bash
gunicorn demo.wsgi:application \
  --bind 0.0.0.0:8000 \
  --workers 2 \
  --access-logfile - \
  --error-logfile -
```

Gunicorn utiliza la misma configuración de Django y envía los logs a stdout y
stderr. Las migraciones se ejecutan una vez antes de iniciar los procesos WSGI.
El número de workers debe ajustarse a CPU, memoria y conexiones disponibles.

La entrega de estáticos del administrador, TLS y la configuración del proxy se
resolverán durante el despliegue productivo. Se incluye integración continua y
un [despliegue local en Kubernetes con Kustomize](../k8s/README.md), con sus
[resultados de verificación](../docs/k8s-evidence/README.md). El despliegue
productivo y Terraform quedan para las siguientes fases.

## Docker y Compose

Ejecutar los comandos de esta sección desde la carpeta que contiene `manage.py`,
`Dockerfile` y `compose.yaml`. Se necesita Docker en ejecución y Compose v2 con
soporte para `--wait`.

La imagen usa dos etapas basadas en `python:3.11-slim-trixie`: una instala solo
`requirements.txt` en un entorno virtual y la otra recibe ese entorno y el código.
Los cambios de código reutilizan la capa de dependencias. Se requieren ruedas
binarias para evitar instalar compiladores. La etiqueta fija Python 3.11 y Debian
Trixie y permite recibir sus parches al reconstruir con `--pull`. La etapa final
aplica las actualizaciones disponibles del sistema y elimina `pip`, `setuptools`
y `wheel`, que solo se necesitan al construir. El cambio desde Bookworm redujo
los hallazgos de Trivy sin modificar el código de Django ni sus dependencias.

Gunicorn arranca directamente con dos workers y escucha en el puerto 8000, como
usuario UID/GID `10001`. El código y las dependencias son propiedad de root y el
usuario de ejecución no puede modificarlos. `.dockerignore` excluye credenciales,
entornos locales, bases de datos, pruebas, documentación y cachés. No se envían
secretos como argumentos de construcción ni se incluye `.env` en la imagen.

Compose define exactamente dos servicios:

- `web`: Django y Gunicorn; publica `127.0.0.1:8000`, tiene filesystem de solo
  lectura, `/tmp` temporal escribible, todas las capacidades Linux retiradas y
  `no-new-privileges`.
- `db`: PostgreSQL `18.7-bookworm`, sin puerto publicado al host. El volumen
  `postgres_data` se monta en `/var/lib/postgresql`, la ruta para PostgreSQL 18.

La red `backend` es interna y contiene ambos servicios. PostgreSQL solamente
pertenece a esa red. `web` también usa `frontend` para permitir la publicación de
su puerto. No se montan el código local ni archivos de credenciales en los
servicios habituales.

### Preparar las variables

Crear `.env` desde `.env.example` solo si no existe. Si ya existe, agregar las
variables faltantes sin sustituir las actuales:

```bash
if [ ! -f .env ]; then cp .env.example .env; fi
python3 -c 'import secrets; print(secrets.token_urlsafe(64))'
python3 -c 'import secrets; print(secrets.token_urlsafe(32))'
```

Guardar el primer valor en `DJANGO_SECRET_KEY` y el segundo en
`POSTGRES_PASSWORD`. Mantener `POSTGRES_DB=devsu`, `POSTGRES_USER=devsu` y
`APP_PORT=8000`, o ajustar los valores según el entorno. `.env` está ignorado por
Git; `.env.example` deja ambos secretos vacíos. Compose falla si falta una clave
obligatoria. Las variables exportadas en el proceso tienen prioridad sobre `.env`.

La contraseña de PostgreSQL debe ser URL-safe porque Compose construye
`DATABASE_URL` con esos valores y el hostname `db`. El generador indicado cumple
ese requisito; Compose no codifica caracteres especiales de contraseñas. En
Compose, `DATABASE_URL` se construye explícitamente y sustituye el valor usado
para ejecución nativa. Conservar `127.0.0.1` en `DJANGO_ALLOWED_HOSTS`, porque los
health checks consultan ese host. `APP_PORT` solo cambia el puerto publicado en el
Mac; dentro del contenedor se mantiene 8000.

Este Compose está destinado al entorno local. La imagen oficial crea el usuario
`POSTGRES_USER` como superusuario de inicialización; aquí se reutiliza para
mantener dos servicios sin scripts adicionales. El despliegue productivo deberá
separar los permisos del usuario de aplicación. Las credenciales no deben
compartirse con entornos reales. Cambiar `POSTGRES_PASSWORD` en `.env` no cambia
la contraseña de una base ya inicializada en el volumen.

### Construir, migrar y levantar

```bash
docker compose config --quiet
docker compose build --pull web
docker compose up -d --wait db
docker compose run --rm --no-deps web python manage.py migrate --noinput
docker compose up -d --wait web
docker compose ps
```

Las migraciones son un paso explícito y único antes de levantar o actualizar los
procesos web. No se ejecutan desde `CMD`, entrypoint ni desde cada worker o
réplica. Si la migración falla, detener el procedimiento y resolver el error antes
de levantar `web`. Serializar este paso por despliegue; no lanzar dos comandos de
migración simultáneos. `--no-deps` evita iniciar otros servicios desde ese comando
y `--rm` elimina el contenedor temporal cuando termina.

### Verificar y operar

```bash
curl -i http://127.0.0.1:8000/health/live/
curl -i http://127.0.0.1:8000/health/ready/
curl -i http://127.0.0.1:8000/api/users/
curl -i -H 'Content-Type: application/json' \
  -d '{"dni":"DOCKER0001","name":"Docker Example"}' \
  http://127.0.0.1:8000/api/users/
docker compose logs --tail=50 web db
docker compose exec web id
```

El Dockerfile comprueba liveness con Python, sin instalar curl. Compose comprueba
readiness para `web` y usa `pg_isready` por TCP para `db`; espera que PostgreSQL
esté sano antes de iniciar Django. `/health/ready/` comprueba conexión, no el
esquema: ejecutar las migraciones sigue siendo obligatorio. Si la base cae,
liveness continúa en `200` y readiness devuelve `503`. Un estado `unhealthy` no
reinicia por sí solo el contenedor ni retira automáticamente el puerto publicado
por Compose.

Las pruebas se excluyen de la imagen productiva. Para ejecutar la suite contra el
PostgreSQL de Compose, montarlas temporalmente en modo de solo lectura:

```bash
docker compose run --rm --no-deps \
  --volume "$PWD/api/tests.py:/app/api/tests.py:ro" \
  --volume "$PWD/demo/test_health.py:/app/demo/test_health.py:ro" \
  --volume "$PWD/demo/test_settings.py:/app/demo/test_settings.py:ro" \
  web python manage.py test --verbosity 2 --noinput
```

Para detener los servicios y conservar los datos:

```bash
docker compose down
```

Solo cuando se quiera borrar deliberadamente la base local y sus datos:

```bash
docker compose down --volumes
```

### Construcción para AMD64 y ARM64

El Dockerfile no fija arquitectura. La misma definición construye imágenes
`linux/amd64` y `linux/arm64`; cada variante instala sus propias ruedas Psycopg.
Compose selecciona la arquitectura del equipo automáticamente.

Para construir un archivo OCI con ambas variantes, sin publicar en un registry:

```bash
docker buildx create --name devsu-multiarch --driver docker-container
docker buildx build --builder devsu-multiarch \
  --platform linux/amd64,linux/arm64 \
  --tag devsu-demo:multiarch \
  --output type=oci,dest=/tmp/devsu-demo.oci.tar .
docker buildx rm devsu-multiarch
```

Crear ese builder solo la primera vez, o reutilizar uno existente que soporte
ambas arquitecturas. El archivo OCI contiene un índice con ambas imágenes; no se
carga automáticamente en el almacén clásico de Docker. El arranque local usa la
imagen nativa creada por `docker compose build`. En macOS ARM64, construir o
ejecutar AMD64 utiliza emulación.

### Resultados de la validación Docker

| Comprobación | Resultado |
| --- | --- |
| Construcción `linux/arm64` y `linux/amd64` | Ambas correctas; también se generó un archivo OCI con las dos variantes. |
| Suite dentro de la imagen ARM64 con PostgreSQL 18.7 | 32 pruebas correctas. |
| Suite dentro de la imagen AMD64 mediante emulación | 32 pruebas correctas con PostgreSQL. |
| Usuario y contenido de imagen | UID/GID `10001`; sin `.env`, tests ni herramientas de desarrollo. |
| Restricciones de ejecución | Filesystem de web de solo lectura, `/tmp` temporal, capacidades retiradas y red backend interna. |
| API HTTP | GET, POST, PUT, PATCH y DELETE correctos; duplicados `400` e inexistentes `404`. |
| Health checks | Ambos servicios `healthy`; al detener PostgreSQL, liveness `200`, readiness `503` y web pasa a `unhealthy`. |
| Recuperación y persistencia | Readiness vuelve a `200`; un usuario persiste después de `compose down` y recrear los contenedores sin borrar el volumen. |
| Comprobación de Dockerfile y dependencias | Sin advertencias de BuildKit ni conflictos de pip. |

Se usaron credenciales temporales fuera del repositorio y un proyecto Compose
aislado. El código Python, las dependencias y el `.env` existente permanecieron
intactos. Las migraciones se ejecutaron desde un contenedor temporal una sola vez
antes del arranque web, sin modificar el comando normal de Gunicorn.

## Integración continua y publicación en GHCR

El workflow vive en [`../.github/workflows/ci.yml`](../.github/workflows/ci.yml),
en la raíz del repositorio. Se ejecuta para Pull Requests dirigidos a `master` y
pushes a `master`. La aplicación continúa en esta subcarpeta; los comandos de Python
utilizan ese directorio y las rutas de artefactos son relativas a la raíz.

El pipeline contiene tres jobs, en este orden:

1. `test`: instala dependencias productivas y de desarrollo, ejecuta `pip check`,
   compila el código con `compileall`, analiza con Ruff y valida configuración y
   migraciones. Ejecuta las pruebas Django contra un service container PostgreSQL
   18.7 y mide cobertura de líneas y ramas con Coverage.py.
2. `image`: construye un solo archivo OCI para `linux/amd64` y `linux/arm64`,
   selecciona explícitamente cada variante y la analiza con Trivy. Conserva el
   archivo para publicación únicamente en pushes a `master` que superen el control.
3. `publish`: solo en `master`, descarga el artefacto por su ID y lo copia a GHCR
   sin reconstruirlo ni cambiar sus digests. No ejecuta ningún despliegue.

La cobertura inicial real es del 93 %. `pyproject.toml` establece `fail_under=90`
para tolerar variaciones pequeñas y bloquear regresiones. XML y HTML se generan
con `--fail-under=0` y el umbral se evalúa en un paso independiente: los reportes
se suben incluso si fallan los tests o el umbral, siempre que exista información
recogida por Coverage. Los reportes se conservan siete días; el OCI, un día.

### Política de vulnerabilidades

La política acordada bloquea la publicación cuando existe una vulnerabilidad
HIGH o CRITICAL **con corrección disponible**. El reporte completo JSON y su
versión de texto incluyen también las HIGH/CRITICAL sin parche. El resumen del
job muestra ambos recuentos, sin presentar las pendientes como corregidas.

Se escanean realmente las dos arquitecturas. Trivy no selecciona de forma fiable
una arquitectura al recibir un archivo local multi-plataforma con `--platform`;
por eso Skopeo extrae un manifest por plataforma antes del escaneo. Skopeo se usa
solo como utilidad de copia de imágenes en el runner, sin añadir código a Django.

La corrección de la imagen cambió Debian Bookworm por Trixie, aplicó parches del
sistema y retiró herramientas de instalación del runtime. La comparación real
por arquitectura pasó de 104 HIGH / 2 CRITICAL / 8 con corrección disponible a
53 HIGH / 0 CRITICAL / 0 con corrección disponible. Las 53 HIGH pendientes no se
han eliminado ni ocultado. Requieren seguimiento y nuevas reconstrucciones cuando
el proveedor publique sus parches.

Las [capturas, JSON originales y registros del antes y después](../docs/ci-evidence/README.md)
son evidencia de validación **local**, equivalente a las etapas del workflow.
No son ejecuciones ni capturas de la interfaz de GitHub Actions.

### Identidad de imagen y permisos

El único tag publicado es el SHA completo del commit:

```text
ghcr.io/jeremymartinez01/devopsprueba2:<SHA_COMPLETO_DEL_COMMIT>
```

No se crean tags `latest` ni tags de rama. Antes de publicar, el job consulta el manifest
remoto: si responde `200`, conserva el tag existente y omite la publicación; solo
un `404` permite crear el tag. Los errores de autenticación, red u otros estados
bloquean la publicación. La concurrencia por repositorio y SHA serializa las
repeticiones de este workflow para evitar carreras entre ellas.

Se publica el mismo OCI que superó Trivy, con `--all --preserve-digests`. El resumen
incluye el tag y el digest del índice multi-arquitectura. GHCR permite que otros
escritores modifiquen tags: este workflow impide sus propias sobrescrituras;
para identificar una imagen de forma estricta, conservar la referencia `@sha256:…`.

Los jobs de validación solo reciben `contents: read`. `packages: write` se concede
exclusivamente a `publish`, que no hace checkout ni ejecuta código del repositorio.
Las acciones están fijadas por SHA completo. La autenticación usa el
`GITHUB_TOKEN` automático del job; no hace falta crear un PAT ni guardar secretos
de Django o PostgreSQL en GitHub. Las credenciales de la base del CI son valores
explícitamente desechables, exclusivos del service container.

### Activación y consulta de resultados

El workflow utiliza `master`, la rama actual del repositorio. Para activarlo,
incluir `.github/workflows/ci.yml` y los demás cambios de CI en un commit y subirlo
a esa rama. Desde la raíz del repositorio, después de revisar los cambios:

```bash
git add .
git commit -m "ci: configurar validaciones y publicación desde master"
git push origin master
```

Ese push activa el pipeline, incluso cuando es el primer commit que incorpora
el workflow. Una vez subido a `master`, revisar la pestaña **Actions**
del repositorio. Cada ejecución conserva los reportes de cobertura y Trivy en
**Artifacts**; el job de publicación muestra la referencia y el digest en su
resumen. La visibilidad inicial de un paquete GHCR puede ser privada; ajustarla
en la configuración del paquete si se necesita descarga pública.

La sintaxis, los comandos de calidad, PostgreSQL, cobertura, ambos builds,
escaneos, rechazo de tags existentes y promoción sin cambios de digest se
validaron localmente. La ejecución alojada en GitHub y la publicación en GHCR
ocurrirán cuando el workflow se suba a `master`; no se han simulado como realizadas.

## API y contrato original

El modelo de negocio `User` conserva `id`, `dni` y `name`. `dni` es obligatorio,
único y de hasta 13 caracteres; `name` es obligatorio y de hasta 30 caracteres.
Este modelo es distinto del usuario de autenticación de Django.

| Ruta | Método | Resultado |
| --- | --- | --- |
| `/api/` | GET | Índice de la API, `200`. |
| `/api/users/` | GET | Array de usuarios, `200`, sin paginación. |
| `/api/users/` | POST | Crea un usuario, `201`. |
| `/api/users/{id}/` | GET | Consulta un usuario, `200`, o `404`. |
| `/api/users/{id}/` | PUT / PATCH | Actualiza un usuario, `200`. |
| `/api/users/{id}/` | DELETE | Elimina un usuario, `204`. |
| `/admin/` | Navegador | Administración Django con autenticación. |

Ejemplo de cuerpo para crear un usuario:

```json
{"dni": "09876543210", "name": "Example"}
```

La respuesta incluye esos campos y el `id` generado. Un DNI duplicado mantiene
`400` con `{"detail":"User already exists"}`. Consultar un usuario inexistente
mantiene `404` con `{"detail":"Not found."}`. Los errores de validación se
expresan por campo según DRF. Las rutas canónicas incluyen barra final.

DRF 3.18 expone el texto de `Http404` de Django de forma distinta a DRF 3.14.
`UserViewSet.get_object()` normaliza ese error para conservar el mensaje original
`Not found.` tanto en consultas como en actualizaciones y borrados inexistentes.

La API de negocio mantiene el acceso anónimo original. No se han añadido
permisos, autenticación, paginación ni nuevas reglas de validación del DNI.

## Salud

Ambas rutas permiten GET y HEAD, no necesitan autenticación y devuelven
respuestas que no se deben almacenar en caché:

| Ruta | Verificación | Respuesta |
| --- | --- | --- |
| `/health/live/` | El proceso puede responder; no consulta la base de datos. | `200`, `{"status":"ok"}`. |
| `/health/ready/` | Ejecuta `SELECT 1` en la base configurada, sin modificar datos. | `200`, `{"status":"ok"}`; ante un error de base, `503`, `{"status":"unavailable"}`. |

Readiness no comprueba migraciones ni tablas de negocio. Los errores no exponen
hosts, credenciales ni detalles de consultas. Una caída de la base no convierte
liveness en un fallo: permite distinguir retirar tráfico de reiniciar procesos.

```bash
curl -i http://127.0.0.1:8000/health/live/
curl -i http://127.0.0.1:8000/health/ready/
```

## Pruebas y calidad

```bash
python manage.py test --verbosity 2
coverage run manage.py test
coverage report
ruff check --no-cache .
python manage.py makemigrations --check --dry-run
python -m pip check
```

Las pruebas conservan los casos originales y añaden salud con y sin base de
datos, duplicados, usuarios inexistentes y regresión de PUT/PATCH/DELETE. Usan
los IDs realmente asignados, sin asumir secuencias consecutivas; esto permite
utilizar PostgreSQL, cuyas secuencias no se revierten con cada rollback.
También comprueban la configuración por entorno, la prioridad frente a `.env`,
la selección del motor y la conservación de opciones TLS de PostgreSQL.

El runner crea y elimina su propia base de pruebas. Para ejecutarlo con
PostgreSQL, definir `DATABASE_URL` y utilizar un usuario de pruebas con permiso
`CREATEDB`; no conceder ese privilegio al usuario de ejecución en producción.

`pyproject.toml` configura Ruff para Python 3.11 y cobertura de líneas y ramas
para `api` y `demo`, excluyendo los propios tests y las migraciones generadas.

### Resultados de la preparación Django

Validación realizada en macOS ARM64 con Python 3.11.7:

| Comprobación | Resultado |
| --- | --- |
| Suite completa con SQLite | 32 pruebas correctas. |
| Suite completa con PostgreSQL 18.6 real y temporal | 32 pruebas correctas. |
| Coverage.py, líneas y ramas | 93 % global; 100 % en `demo/health.py` y `api/views.py`. |
| Ruff y `pip check` | Sin errores. |
| Migraciones con ambos motores | Aplicación correcta, sin migraciones nuevas pendientes. |
| Gunicorn, dos workers y sin `.env` | Arranque y API correctos usando solo variables del proceso. |
| Caída real de PostgreSQL con Gunicorn | Liveness `200`, readiness `503`; readiness vuelve a `200` tras recuperar la base. |
| Host HTTP no permitido | Rechazado con `400` con `DEBUG=False`. |

La cobertura incluye los módulos WSGI/ASGI, que no carga el runner de tests;
el arranque WSGI se verificó adicionalmente mediante Gunicorn. Los servicios de
validación fueron aislados y temporales; no se utilizó un servicio PostgreSQL
existente ni se modificó el `.env` local.

## Versiones y motivos de actualización

Versiones verificadas en PyPI y fuentes oficiales el 27 de noviembre de 2026:

| Dependencia | Original | Actual | Motivo |
| --- | --- | --- | --- |
| Django | 4.2 | 5.2.19 | Último parche de 5.2 LTS, soportado hasta abril de 2028; 4.2 terminó soporte el 7 de abril de 2026. Mantiene Python 3.11. |
| Django REST Framework | 3.14.0 | 3.18.3 | Versión vigente compatible con Django 5.2 y Python 3.11. |
| django-environ | 0.10.0 | 0.14.0 | Versión vigente con soporte para Django 5.2 y lectura tipada de configuración. |
| Gunicorn | Ausente | 27.0.1 | Servidor WSGI compatible con Python 3.11; evita utilizar el servidor de desarrollo como servidor productivo. |
| Psycopg | Ausente | 3.3.9 | Controlador PostgreSQL 3 compatible con Django 5.2 y con ruedas ARM64. |
| Ruff | Ausente | 0.17.6 | Análisis estático, solo en desarrollo. |
| Coverage.py | Ausente | 7.17.5 | Cobertura de líneas y ramas, solo en desarrollo. |

Las dependencias directas se fijan a versiones exactas. Sus dependencias
transitivas se resuelven con pip; estos archivos no constituyen un lock completo.
No se han cambiado el esquema ni las migraciones de negocio.

Fuentes:

- [Soporte de Django](https://www.djangoproject.com/download/) y
  [compatibilidad de Django 5.2](https://docs.djangoproject.com/en/5.2/releases/5.2/).
- [Versiones de DRF](https://www.django-rest-framework.org/community/release-notes/) y
  [metadatos de DRF](https://pypi.org/project/djangorestframework/3.18.3/).
- [django-environ](https://pypi.org/project/django-environ/0.14.0/).
- [Ejecución de Gunicorn](https://gunicorn.org/run/).
- [PostgreSQL en Django](https://docs.djangoproject.com/en/5.2/ref/databases/) e
  [instalación de Psycopg](https://www.psycopg.org/psycopg3/docs/basic/install.html).
- [Ruff](https://pypi.org/project/ruff/0.17.6/) y
  [Coverage.py](https://pypi.org/project/coverage/7.17.5/).
- [Construcción multi-stage](https://docs.docker.com/build/building/multi-stage/),
  [multi-plataforma](https://docs.docker.com/build/building/multi-platform/) y
  [orden de arranque de Compose](https://docs.docker.com/compose/how-tos/startup-order/).
- [Imagen oficial PostgreSQL y volumen para versión 18](https://hub.docker.com/_/postgres).

## License

Copyright © 2023 Devsu. All rights reserved.
