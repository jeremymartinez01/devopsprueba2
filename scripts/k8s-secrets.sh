#!/usr/bin/env bash
set -euo pipefail
set +x
umask 077

if [[ $# -ne 1 ]]; then
  printf 'Uso: %s /ruta/fuera/del/repositorio/k8s-local.env\n' "$0" >&2
  exit 2
fi

script_dir="$(CDPATH= cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)"
repo_dir="$(dirname -- "$script_dir")"
context="${KUBE_CONTEXT:-k3d-devops-demo}"
namespace="${NAMESPACE:-devsu-local}"

python3 - "$repo_dir" "$1" "$context" "$namespace" <<'PY'
import base64
import json
from pathlib import Path
import re
import shlex
import stat
import subprocess
import sys
from urllib.parse import quote


def fail(message):
    raise SystemExit(message)


repo = Path(sys.argv[1]).resolve()
try:
    env_file = Path(sys.argv[2]).expanduser().resolve(strict=True)
except (OSError, RuntimeError):
    fail("No se puede abrir el archivo de credenciales indicado.")
context, namespace = sys.argv[3:5]
if env_file == repo or repo in env_file.parents:
    fail("El archivo de credenciales debe estar fuera del repositorio.")
if not env_file.is_file():
    fail("La ruta de credenciales debe ser un archivo.")
if stat.S_IMODE(env_file.stat().st_mode) & 0o077:
    fail("El archivo de credenciales debe ser privado: ejecutar chmod 600 sobre él.")
if not context.strip():
    fail("KUBE_CONTEXT no puede estar vacío.")
if not re.fullmatch(r"[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?", namespace):
    fail("NAMESPACE debe ser un nombre Kubernetes válido de hasta 63 caracteres.")

allowed = {"DJANGO_SECRET_KEY", "POSTGRES_PASSWORD", "POSTGRES_DB", "POSTGRES_USER"}
values = {}
try:
    lines = env_file.read_text().splitlines()
except (OSError, UnicodeError):
    fail("No se puede leer el archivo de credenciales como texto UTF-8.")
for number, line in enumerate(lines, 1):
    if not line.strip() or line.lstrip().startswith("#"):
        continue
    key, separator, raw = line.partition("=")
    key = key.strip()
    if not separator or key not in allowed or key in values:
        fail(f"Variable desconocida, duplicada o formato inválido en línea {number}.")
    try:
        parts = shlex.split(raw, comments=True, posix=True)
    except ValueError:
        fail(f"Comillas inválidas en línea {number}.")
    if len(parts) > 1:
        fail(f"Usar comillas para valores con espacios en línea {number}.")
    values[key] = parts[0] if parts else ""

for key in ("DJANGO_SECRET_KEY", "POSTGRES_PASSWORD"):
    if not values.get(key, "").strip():
        fail(f"Falta un valor no vacío para {key}.")

database = values.get("POSTGRES_DB", "devsu")
user = values.get("POSTGRES_USER", "devsu")
if not database or not user:
    fail("POSTGRES_DB y POSTGRES_USER no pueden estar vacíos.")
password = values["POSTGRES_PASSWORD"]
database_url = (
    f"postgresql://{quote(user, safe='')}:{quote(password, safe='')}"
    f"@postgres:5432/{quote(database, safe='')}"
)


def secret(name, data):
    return {
        "apiVersion": "v1",
        "kind": "Secret",
        "metadata": {"name": name, "namespace": namespace},
        "type": "Opaque",
        # Kubernetes data uses base64 encoding; it is not encryption.
        "data": {
            key: base64.b64encode(value.encode()).decode()
            for key, value in data.items()
        },
    }


items = [
    secret("django-secrets", {
        "DJANGO_SECRET_KEY": values["DJANGO_SECRET_KEY"],
        "DATABASE_URL": database_url,
    }),
    secret("postgres-credentials", {"POSTGRES_PASSWORD": password}),
]
kubectl = ["kubectl", "--context", context, "--namespace", namespace]
try:
    namespace_check = subprocess.run(
        kubectl + ["get", "namespace", namespace, "--output=name"],
        capture_output=True, text=True,
    )
except FileNotFoundError:
    fail("No se encontró kubectl en PATH.")
if namespace_check.returncode:
    fail("No se puede acceder al namespace indicado; créalo antes y verifica contexto y permisos.")

result = subprocess.run(
    kubectl + [
        "apply", "--server-side", "--field-manager=devsu-secrets", "-f", "-",
    ],
    input=json.dumps({"apiVersion": "v1", "kind": "List", "items": items}),
    capture_output=True, text=True,
)
if result.returncode:
    message = result.stderr.strip()
    sensitive = {values["DJANGO_SECRET_KEY"], password, quote(password, safe=''), database_url}
    sensitive.update(value for item in items for value in item["data"].values())
    for value in sorted(sensitive, key=len, reverse=True):
        if value:
            message = message.replace(value, "<redacted>")
    fail("No se pudieron aplicar los Secrets. " + message)

print(result.stdout.strip())
print(f"Secrets aplicados en contexto {context}, namespace {namespace}; valores no mostrados.")
PY
