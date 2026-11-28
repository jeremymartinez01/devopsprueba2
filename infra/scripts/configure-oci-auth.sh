#!/usr/bin/env bash
set -euo pipefail
set +x
umask 077

# Never modify the developer's existing ~/.oci/config. This helper is exclusively
# for disposable GitHub-hosted runners and refuses pre-existing credential files.
if [[ "${GITHUB_ACTIONS:-}" != "true" ]]; then
  echo "Este script solo se utiliza en GitHub Actions; localmente usa el perfil devops existente." >&2
  exit 1
fi

python3 - <<'PY'
import os
from pathlib import Path
import subprocess

names = (
    "OCI_TENANCY_OCID", "OCI_USER_OCID", "OCI_FINGERPRINT",
    "OCI_PRIVATE_KEY", "OCI_REGION",
)
values = {name: os.environ.get(name, "").strip() for name in names}
if any(not value for value in values.values()):
    raise SystemExit("Faltan Secrets o Variables OCI del Environment infrastructure.")
if any("\n" in value or "\r" in value for name, value in values.items() if name != "OCI_PRIVATE_KEY"):
    raise SystemExit("Los identificadores OCI y la región deben ocupar una sola línea.")

directory = Path.home() / ".oci"
directory.mkdir(mode=0o700, exist_ok=True)
config = directory / "config"
key = directory / "terraform_api_key.pem"
if config.exists() or key.exists():
    raise SystemExit("Se encontraron credenciales OCI existentes; no se sobrescriben.")
try:
    with key.open("x") as stream:
        stream.write(values["OCI_PRIVATE_KEY"].replace("\r\n", "\n") + "\n")
    key.chmod(0o600)
    check = subprocess.run(
        ["openssl", "pkey", "-in", str(key), "-passin", "pass:", "-noout"],
        capture_output=True,
    )
    if check.returncode:
        raise ValueError("OCI_PRIVATE_KEY debe ser una clave PEM válida sin passphrase.")
    text = (
        "[devops]\n"
        f"tenancy={values['OCI_TENANCY_OCID']}\n"
        f"user={values['OCI_USER_OCID']}\n"
        f"fingerprint={values['OCI_FINGERPRINT']}\n"
        f"key_file={key}\n"
        f"region={values['OCI_REGION']}\n"
    )
    with config.open("x") as stream:
        stream.write(text)
    config.chmod(0o600)
except Exception:
    key.unlink(missing_ok=True)
    config.unlink(missing_ok=True)
    raise SystemExit("No se pudo preparar el perfil OCI temporal; revisa los Secrets sin imprimirlos.") from None
print("Perfil OCI devops temporal preparado fuera del checkout.")
PY
