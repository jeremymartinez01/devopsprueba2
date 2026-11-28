#!/usr/bin/env python3
"""Promote a successful CI release to Git; never connect to Kubernetes."""

import argparse
import base64
import json
import os
import re
import subprocess
import sys
import urllib.request
from pathlib import Path

MANAGED_PATH = "k8s/overlays/cloud/kustomization.yaml"
EXPECTED_REPOSITORY = "jeremymartinez01/devopsprueba2"
BRANCH = "master"
REQUIRED_JOBS = {
    "Dependencies, build, lint, tests and coverage",
    "Multi-architecture Docker Build and Trivy",
    "Publish the scanned image to GHCR",
}
SCAN_STEP = "Scan AMD64 and ARM64 with Trivy"


def require(condition, message):
    if not condition:
        raise ValueError(message)


def validate_release(release, repository, source_sha, run_id, attempt):
    """A release descriptor is data, not code or an image tag to trust blindly."""
    require(repository == EXPECTED_REPOSITORY, "Unexpected deployment repository.")
    require(isinstance(release, dict), "Release descriptor must be a JSON object.")
    require(isinstance(release.get("digest"), str), "Release digest must be a string.")
    require(re.fullmatch(r"[0-9a-f]{40}", source_sha), "Invalid validated commit SHA.")
    require(release.get("repository") == repository, "Release repository differs from CI.")
    require(release.get("commit") == source_sha, "Release commit differs from validated CI.")
    require(str(release.get("ci_run_id")) == str(run_id), "Release CI run differs.")
    require(str(release.get("ci_run_attempt")) == str(attempt), "Release CI attempt differs.")
    require(release.get("image") == "ghcr.io/" + repository.lower(), "Unexpected registry image.")
    require(re.fullmatch(r"sha256:[0-9a-f]{64}", release.get("digest", "")), "Invalid OCI digest.")
    require(
        release.get("platforms") == ["linux/amd64", "linux/arm64"],
        "Both validated image architectures are required, in canonical order.",
    )
    require(release.get("security_gate") == "passed", "Release did not pass the security gate.")
    return release


def validate_ci_run(run, workflow_id, jobs, repository, expected_sha):
    require(repository == EXPECTED_REPOSITORY, "Unexpected deployment repository.")
    require(
        run.get("repository", {}).get("full_name") == repository
        and run.get("head_repository", {}).get("full_name") == repository,
        "CI must originate in this repository, not a fork.",
    )
    require(run.get("workflow_id") == workflow_id, "Source run is not the CI workflow.")
    require(
        run.get("event") == "push" and run.get("head_branch") == BRANCH
        and run.get("head_sha") == expected_sha
        and run.get("status") == "completed" and run.get("conclusion") == "success",
        "Only successful push CI runs on master can be promoted.",
    )
    by_name = {job["name"]: job for job in jobs}
    require(REQUIRED_JOBS <= by_name.keys(), "Required CI jobs are missing.")
    require(
        all(by_name[name].get("conclusion") == "success" for name in REQUIRED_JOBS),
        "Tests, multi-architecture security scan and publication must all succeed.",
    )
    scan = by_name["Multi-architecture Docker Build and Trivy"]
    require(
        any(step.get("name") == SCAN_STEP and step.get("conclusion") == "success"
            for step in scan.get("steps", [])),
        "The Trivy gate step must have succeeded.",
    )


def image_block(text):
    """Read the deliberately small, single-image Kustomize block, failing closed.

    Everything outside images is preserved byte-for-byte. Complex YAML aliases,
    inline mappings or multiple image entries require a reviewed helper change.
    """
    lines = text.splitlines(keepends=True)
    starts = [i for i, line in enumerate(lines) if re.fullmatch(r"images:\s*\n?", line)]
    require(len(starts) == 1, "Expected exactly one top-level images block.")
    start = starts[0]
    end = next((i for i in range(start + 1, len(lines))
                if re.match(r"^[A-Za-z][A-Za-z0-9_-]*:", lines[i])), len(lines))
    content = [line.rstrip("\n") for line in lines[start + 1:end]
               if line.strip() and not line.lstrip().startswith("#")]
    require(content and content[0] == "  - name: devsu-django", "Unexpected managed image selector.")
    fields = {}
    for line in content[1:]:
        match = re.fullmatch(r"    (newName|newTag|digest): ([A-Za-z0-9_./:@+-]+)", line)
        require(match is not None, "Unsupported or ambiguous image field.")
        key, value = match.groups()
        require(key not in fields, "Duplicate image field.")
        fields[key] = value
    require("newName" in fields, "Managed image has no registry name.")
    require(("newTag" in fields) != ("digest" in fields), "Use a single tag or digest reference.")
    return lines, start, end, fields


def update_image(text, image, digest):
    lines, start, end, fields = image_block(text)
    require(fields["newName"] == image, "The overlay points to a different image repository.")
    reference = next(i for i in range(start + 1, end)
                     if re.fullmatch(r"    (newTag|digest): [A-Za-z0-9_./:@+-]+\n?", lines[i]))
    lines[reference] = f"    digest: {digest}\n"
    return "".join(lines)


class Git:
    def __init__(self, root, token):
        self.root = Path(root)
        self.env = os.environ.copy()
        authorization = base64.b64encode(("x-access-token:" + token).encode()).decode()
        self.env.update({
            "GIT_TERMINAL_PROMPT": "0", "GIT_TRACE": "0", "GIT_CURL_VERBOSE": "0",
            "GIT_CONFIG_COUNT": "1",
            "GIT_CONFIG_KEY_0": "http.https://github.com/.extraheader",
            "GIT_CONFIG_VALUE_0": "AUTHORIZATION: basic " + authorization,
        })

    def run(self, *args, check=True):
        result = subprocess.run(
            ["git", *args], check=False, cwd=self.root, env=self.env,
            capture_output=True, text=True,
        )
        if check and result.returncode:
            # Do not print credential-related diagnostics or environment values.
            raise ValueError("Git operation failed: " + args[0])
        return result

    def remote_head(self):
        return self.run("ls-remote", "--exit-code", "origin", "refs/heads/" + BRANCH).stdout.split()[0]


def promote(root, release, token):
    """Write only when master still equals the validated source; never rebase/force."""
    git = Git(root, token)
    expected_origin = "https://github.com/" + EXPECTED_REPOSITORY
    origin = git.run("remote", "get-url", "origin").stdout.strip()
    require(origin in {expected_origin, expected_origin + ".git"}, "Unexpected Git remote URL.")
    require(not git.run("status", "--porcelain", "--untracked-files=no").stdout, "Tracked checkout is dirty.")
    git.run("fetch", "--no-tags", "origin", BRANCH)
    head = git.run("rev-parse", "FETCH_HEAD").stdout.strip()
    source = release["commit"]
    if head != source:
        # A rerun can observe its own completed promotion. It must never write
        # through an unrelated master commit, a newer release or a manual rollback.
        parents = git.run("rev-list", "--parents", "-n", "1", head).stdout.split()[1:]
        changed = git.run("diff-tree", "--no-commit-id", "--name-only", "-r", head).stdout.splitlines()
        current = git.run("show", head + ":" + MANAGED_PATH).stdout
        _, _, _, fields = image_block(current)
        if parents == [source] and changed == [MANAGED_PATH] and fields.get("digest") == release["digest"]:
            return {"status": "already-published", "commit": head, "source": source}
        return {"status": "superseded", "commit": head, "source": source}
    git.run("checkout", "--detach", head)
    path = Path(root) / MANAGED_PATH
    original = path.read_text()
    updated = update_image(original, release["image"], release["digest"])
    if original == updated:
        return {"status": "already-published", "commit": head, "source": source}
    path.write_text(updated)
    git.run("add", "--", MANAGED_PATH)
    require(
        git.run("diff", "--cached", "--name-only").stdout.splitlines() == [MANAGED_PATH],
        "Promotion may change only the managed image reference.",
    )
    git.run(
        "-c", "user.name=github-actions[bot]",
        "-c", "user.email=41898282+github-actions[bot]@users.noreply.github.com",
        "-c", "commit.gpgsign=false", "commit", "-m",
        f"chore(gitops): deploy {source} [skip ci]",
    )
    commit = git.run("rev-parse", "HEAD").stdout.strip()
    if git.remote_head() != source:
        return {"status": "superseded", "commit": None, "source": source}
    pushed = git.run("push", "--porcelain", "origin", "HEAD:refs/heads/" + BRANCH, check=False)
    if pushed.returncode:
        if git.remote_head() != source:
            return {"status": "superseded", "commit": None, "source": source}
        raise ValueError("Git refused the promotion; check token write permissions and master branch protection.")
    return {"status": "git-published", "commit": commit, "source": source}


def api(path):
    require(os.environ.get("GITHUB_API_URL", "https://api.github.com") == "https://api.github.com", "Unexpected API endpoint.")
    request = urllib.request.Request(
        "https://api.github.com/repos/" + EXPECTED_REPOSITORY + path,
        headers={"Authorization": "Bearer " + os.environ["GH_TOKEN"], "Accept": "application/vnd.github+json"},
    )
    with urllib.request.urlopen(request, timeout=30) as response:
        return json.load(response)


def verify_run():
    run_id = os.environ["CI_RUN_ID"]
    expected_sha = os.environ["CI_SOURCE_SHA"]
    require(re.fullmatch(r"[1-9][0-9]*", run_id), "Invalid CI run ID.")
    run = api("/actions/runs/" + run_id)
    workflow = api("/actions/workflows/ci.yml")
    attempt = str(run["run_attempt"])
    jobs = api(f"/actions/runs/{run_id}/attempts/{attempt}/jobs?per_page=100")
    require(jobs.get("total_count", 0) <= 100, "Unexpected CI job count; refusing incomplete provenance.")
    validate_ci_run(run, workflow["id"], jobs["jobs"], os.environ["GITHUB_REPOSITORY"], expected_sha)
    with open(os.environ["GITHUB_OUTPUT"], "a") as output:
        output.write(f"artifact=release-{run_id}-{attempt}\nattempt={attempt}\n")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("operation", choices=("verify-run", "promote"))
    parser.add_argument("--release", type=Path)
    parser.add_argument("--root", type=Path, default=Path.cwd())
    args = parser.parse_args()
    if args.operation == "verify-run":
        verify_run()
        return
    require(args.release is not None, "A CI release descriptor is required.")
    release = validate_release(
        json.loads(args.release.read_text()), os.environ["GITHUB_REPOSITORY"],
        os.environ["CI_SOURCE_SHA"], os.environ["CI_RUN_ID"], os.environ["CI_RUN_ATTEMPT"],
    )
    result = promote(args.root, release, os.environ["GH_TOKEN"])
    print(json.dumps(result))
    with open(os.environ["GITHUB_OUTPUT"], "a") as output:
        output.write(f"status={result['status']}\ncommit={result['commit'] or ''}\n")
    with open(os.environ["GITHUB_STEP_SUMMARY"], "a") as summary:
        summary.write("### GitOps publication\n")
        summary.write(f"Status: `{result['status']}`\n\nImage: `{release['image']}@{release['digest']}`\n")
        summary.write(f"\nValidated application commit: `{release['commit']}`\n")
        if result["commit"]:
            summary.write(f"\nGit revision: `{result['commit']}`\n")
        summary.write("\nThis reports Git publication only. Kubernetes synchronization, health and PostSync smoke tests must be verified in ArgoCD.\n")


if __name__ == "__main__":
    try:
        main()
    except (ValueError, KeyError, OSError, json.JSONDecodeError) as error:
        print("GitOps promotion refused: " + str(error), file=sys.stderr)
        raise SystemExit(1)
