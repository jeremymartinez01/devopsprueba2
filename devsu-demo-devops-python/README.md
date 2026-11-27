# Demo DevOps Python

API de usuarios construida con Django y Django REST Framework. Esta fase prepara
la configuración de la aplicación y su ejecución WSGI para futuros contenedores.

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
resolverán durante el despliegue. Esta fase no introduce Docker, CI/CD,
manifiestos Kubernetes ni Terraform.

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

### Resultados de esta fase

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

## License

Copyright © 2023 Devsu. All rights reserved.
