# Aplicación Django

API de usuarios con Django y Django REST Framework. Utilicé Gunicorn para servir
la aplicación en contenedores y Psycopg para conectar con PostgreSQL. SQLite sigue
disponible para desarrollo local. La lógica de usuarios se conserva.

## Ejecutar en macOS

Desde la raíz del repositorio, con Python 3.11 instalado:

```bash
cd devsu-demo-devops-python
python3.11 -m venv .venv
source .venv/bin/activate
python -m pip install -r requirements-dev.txt
if [ ! -f .env ]; then cp .env.example .env; fi
python -c 'import secrets; print(secrets.token_urlsafe(64))'
```

Guardar la clave generada en `DJANGO_SECRET_KEY` dentro de `.env`. No subir ese
archivo a Git. `requirements.txt` contiene las dependencias de ejecución;
`requirements-dev.txt` agrega Ruff y Coverage.

| Variable | Configuración |
| --- | --- |
| `DJANGO_SECRET_KEY` | Obligatoria; generar una clave propia por entorno. |
| `DJANGO_DEBUG` | `False`; activar solo durante el desarrollo. |
| `DJANGO_ALLOWED_HOSTS` | `localhost,127.0.0.1,[::1]`; hosts separados por comas, sin puerto. |
| `DATABASE_URL` | Vacía para SQLite; para PostgreSQL, indicar su URL de conexión. |
| `DATABASE_NAME` | `db.sqlite3`, si no se define `DATABASE_URL`. |
| `POSTGRES_DB`, `POSTGRES_USER` | `devsu`; se utilizan en Compose. |
| `POSTGRES_PASSWORD` | Obligatoria en Compose; generar otro valor con `secrets.token_urlsafe(32)`. |
| `APP_PORT` | `8000`; cambia el puerto de Compose en el Mac. |

Para SQLite, dejar `DATABASE_URL` vacía y ejecutar:

```bash
python manage.py migrate
python manage.py runserver 127.0.0.1:8000
```

Abrir <http://127.0.0.1:8000/api/users/>. Para PostgreSQL nativo, crear antes la base
y configurar `DATABASE_URL=postgresql://APP_USER:REPLACE_ME@127.0.0.1:5432/APP_DATABASE`.
Codificar los caracteres especiales de la contraseña en formato URL. Las variables
exportadas en la terminal tienen prioridad sobre `.env`.

Para probar Gunicorn, detener `runserver` y ejecutar:

```bash
gunicorn demo.wsgi:application --bind 127.0.0.1:8000 --workers 2 --access-logfile - --error-logfile -
```

## Rutas

| Ruta | Uso |
| --- | --- |
| `/api/users/` | GET para listar y POST para crear usuarios. |
| `/api/users/{id}/` | GET, PUT, PATCH y DELETE sobre un usuario. |
| `/health/live/` | `200` si el proceso responde. |
| `/health/ready/` | `200` si responde la base; `503` si falla la conexión. |
| `/admin/` | Administración de Django con autenticación. |

Para crear un usuario, enviar `{"dni":"09876543210","name":"Example"}`.
Un DNI duplicado devuelve `400`; un usuario inexistente, `404`. La API conserva
el acceso anónimo original y el listado sin paginación.

## Pruebas

Con el entorno virtual activo y `.env` configurado:

```bash
python -m pip check
python -m compileall -q api demo manage.py
ruff check --no-cache .
python manage.py makemigrations --check --dry-run
coverage run manage.py test --verbosity 2 --noinput
coverage report
```

Coverage exige al menos 90 %. La suite incluye usuarios duplicados, inexistentes,
health checks y configuración por entorno. En CI se ejecuta contra PostgreSQL;
para hacerlo localmente, el usuario necesita permiso para crear la base de pruebas.

## Docker Compose

Ejecutar desde esta carpeta con Docker activo. Completar `DJANGO_SECRET_KEY` y
`POSTGRES_PASSWORD` en `.env` antes de construir. Para la contraseña, utilizar el
generador anterior: Compose necesita un valor seguro para incluirlo en una URL.

```bash
docker compose config --quiet
docker compose build --pull web
docker compose up -d --wait db
docker compose run --rm --no-deps web python manage.py migrate --noinput
docker compose up -d --wait web
docker compose ps
curl -i http://127.0.0.1:8000/health/live/
curl -i http://127.0.0.1:8000/health/ready/
curl -i http://127.0.0.1:8000/api/users/
```

Las migraciones se ejecutan una vez antes de iniciar o actualizar `web`. Si fallan,
resolver el error antes de continuar; no lanzar dos migraciones a la vez.

Utilicé una imagen Python slim con dos etapas, dependencias productivas y usuario
`10001`. Soporta AMD64 y ARM64. Gunicorn escucha en el puerto interno 8000.
Compose publica ese puerto solo en localhost; PostgreSQL queda en una red interna
con un volumen persistente. Los secretos no se incluyen en la imagen.

Para revisar logs, usar `docker compose logs --tail=50 web db`. Para detener los
servicios conservando los datos, usar `docker compose down`. Agregar `--volumes`
borra la base local. Cambiar la contraseña en `.env` no actualiza una base existente.

El flujo de CI/CD está en el [README principal](../README.md) y los comandos de
Kubernetes local, en la [guía K3d](../k8s/README.md).
