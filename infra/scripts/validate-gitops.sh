#!/usr/bin/env bash
set -euo pipefail

repo_dir="$(CDPATH= cd -- "$(dirname -- "${BASH_SOURCE[0]}")/../.." && pwd)"
work_dir="$(mktemp -d)"
trap 'rm -rf "$work_dir"' EXIT

# The same release lock is used by Terraform/cloud-init. No cluster connection,
# cloud credentials or Kubernetes apply is needed to render these manifests.
read -r argocd_version expected_digest < <(
  python3 - "$repo_dir/infra/oci/argocd/release.json" <<'PY'
import json
import sys
from pathlib import Path
release = json.loads(Path(sys.argv[1]).read_text())
print(release["version"], release["manifest_sha256"])
PY
)
curl --fail --silent --show-error --location --retry 3 --max-time 180 \
  "https://raw.githubusercontent.com/argoproj/argo-cd/$argocd_version/manifests/install.yaml" \
  -o "$work_dir/install.yaml"
python3 - "$work_dir/install.yaml" "$expected_digest" <<'PY'
import hashlib
import sys
from pathlib import Path
if hashlib.sha256(Path(sys.argv[1]).read_bytes()).hexdigest() != sys.argv[2]:
    raise SystemExit("El manifiesto ArgoCD no coincide con el checksum revisado.")
PY
cp "$repo_dir/infra/oci/argocd/kustomization.yaml" "$work_dir/kustomization.yaml"
kubectl kustomize "$work_dir" > /dev/null
kubectl kustomize "$repo_dir/k8s/argocd" > /dev/null
kubectl kustomize "$repo_dir/k8s/overlays/cloud" > /dev/null
kubectl kustomize "$repo_dir/k8s/overlays/cloud/migrations" > /dev/null
echo "ArgoCD checksum and all GitOps/cloud Kustomize renders passed; no resources applied."
