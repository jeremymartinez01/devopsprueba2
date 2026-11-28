"""Promotion safety tests; Git/API interactions are mocked, never remote writes."""

import importlib.util
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

SPEC = importlib.util.spec_from_file_location(
    "gitops_promote", Path(__file__).resolve().parents[1] / "gitops-promote.py",
)
PROMOTE = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(PROMOTE)
SHA = "a" * 40
OTHER = "b" * 40
DIGEST = "sha256:" + "c" * 64
REPOSITORY = "jeremymartinez01/devopsprueba2"
IMAGE = "ghcr.io/" + REPOSITORY
MANIFEST = (
    "apiVersion: kustomize.config.k8s.io/v1beta1\n"
    "kind: Kustomization\nnamespace: devsu-cloud\n"
    "resources:\n  - ../../base\nimages:\n"
    "  - name: devsu-django\n"
    f"    newName: {IMAGE}\n"
    f"    newTag: {SHA}\n"
    "# Keep all non-image configuration unchanged.\n"
    "patches:\n  - path: configmap-patch.yaml\n"
)


def release():
    return {
        "repository": REPOSITORY, "commit": SHA, "image": IMAGE,
        "digest": DIGEST, "platforms": ["linux/amd64", "linux/arm64"],
        "ci_run_id": "123", "ci_run_attempt": "2", "security_gate": "passed",
    }


def ci_run():
    return {
        "repository": {"full_name": REPOSITORY},
        "head_repository": {"full_name": REPOSITORY}, "workflow_id": 7,
        "event": "push", "head_branch": "master", "head_sha": SHA,
        "status": "completed", "conclusion": "success",
    }


def jobs():
    return [
        {"name": name, "conclusion": "success", "steps": [
            {"name": PROMOTE.SCAN_STEP, "conclusion": "success"},
        ]}
        for name in PROMOTE.REQUIRED_JOBS
    ]


class ReleaseValidationTests(unittest.TestCase):
    def test_release_must_match_successful_ci_and_both_platforms(self):
        self.assertEqual(PROMOTE.validate_release(release(), REPOSITORY, SHA, "123", "2"), release())
        changes = {
            "commit": OTHER, "repository": "untrusted/fork", "image": "ghcr.io/untrusted/image",
            "digest": "latest", "security_gate": "failed", "platforms": ["linux/amd64"],
            "ci_run_id": "999", "ci_run_attempt": "1",
        }
        for key, value in changes.items():
            with self.subTest(key=key), self.assertRaises(ValueError):
                PROMOTE.validate_release({**release(), key: value}, REPOSITORY, SHA, "123", "2")

    def test_malformed_descriptor_fails_closed(self):
        for value in ([], None, {**release(), "digest": 123}):
            with self.subTest(value=value), self.assertRaises(ValueError):
                PROMOTE.validate_release(value, REPOSITORY, SHA, "123", "2")

    def test_ci_provenance_and_security_step_are_required(self):
        PROMOTE.validate_ci_run(ci_run(), 7, jobs(), REPOSITORY, SHA)
        for key, value in {"head_branch": "main", "event": "pull_request", "head_sha": OTHER,
                           "conclusion": "failure", "workflow_id": 8,
                           "head_repository": {"full_name": "untrusted/fork"}}.items():
            with self.subTest(key=key), self.assertRaises(ValueError):
                PROMOTE.validate_ci_run({**ci_run(), key: value}, 7, jobs(), REPOSITORY, SHA)
        missing_gate = jobs()
        for job in missing_gate:
            job["steps"] = []
        with self.assertRaises(ValueError):
            PROMOTE.validate_ci_run(ci_run(), 7, missing_gate, REPOSITORY, SHA)
        failed_publication = jobs()
        for job in failed_publication:
            if job["name"] == "Publish the scanned image to GHCR":
                job["conclusion"] = "skipped"
        with self.assertRaises(ValueError):
            PROMOTE.validate_ci_run(ci_run(), 7, failed_publication, REPOSITORY, SHA)


class ManifestTests(unittest.TestCase):
    def test_replace_only_tag_and_preserve_everything_else(self):
        updated = PROMOTE.update_image(MANIFEST, IMAGE, DIGEST)
        self.assertEqual(updated, MANIFEST.replace(f"    newTag: {SHA}\n", f"    digest: {DIGEST}\n"))
        self.assertEqual(PROMOTE.update_image(updated, IMAGE, DIGEST), updated)

    def test_unsupported_yaml_is_rejected_without_rewriting_other_images(self):
        for text in (
            MANIFEST.replace("images:\n", "images: &alias\n"),
            MANIFEST.replace("    newTag:", "    unsupported:"),
            MANIFEST.replace("patches:\n", "  - name: another-image\npatches:\n"),
            MANIFEST.replace("    newTag: " + SHA, "    newTag: " + SHA + "\n    digest: " + DIGEST),
            MANIFEST.replace(IMAGE, "ghcr.io/another/image"),
        ):
            with self.subTest(text=text), self.assertRaises(ValueError):
                PROMOTE.update_image(text, IMAGE, DIGEST)


class FakeGit:
    def __init__(self, root, *, head=SHA, parents=None, remote_heads=None, push_ok=True,
                 changed=None, current=None):
        self.root = root
        self.head = head
        self.parents = parents or [SHA]
        self.remote_heads = iter(remote_heads or [SHA])
        self.push_ok = push_ok
        self.changed = changed or [PROMOTE.MANAGED_PATH]
        self.current = current or PROMOTE.update_image(MANIFEST, IMAGE, DIGEST)
        self.commands = []

    def run(self, *args, check=True):
        self.commands.append(args)
        stdout = ""
        code = 0
        if args[:2] == ("remote", "get-url"):
            stdout = "https://github.com/" + REPOSITORY + ".git\n"
        elif args == ("rev-parse", "FETCH_HEAD"):
            stdout = self.head + "\n"
        elif args == ("rev-parse", "HEAD"):
            stdout = OTHER + "\n"
        elif args[:1] == ("rev-list",):
            stdout = " ".join([self.head] + self.parents) + "\n"
        elif args[:1] == ("diff-tree",):
            stdout = "\n".join(self.changed) + "\n"
        elif args[:1] == ("show",):
            stdout = self.current
        elif args[:3] == ("diff", "--cached", "--name-only"):
            stdout = PROMOTE.MANAGED_PATH + "\n"
        elif args[:1] == ("push",):
            code = 0 if self.push_ok else 1
        return subprocess.CompletedProcess(args, code, stdout, "")

    def remote_head(self):
        return next(self.remote_heads)


class PromotionRaceTests(unittest.TestCase):
    def setUp(self):
        self.directory = tempfile.TemporaryDirectory()
        self.root = Path(self.directory.name)
        self.path = self.root / PROMOTE.MANAGED_PATH
        self.path.parent.mkdir(parents=True)
        self.path.write_text(MANIFEST)
        self.addCleanup(self.directory.cleanup)

    def execute(self, fake):
        with patch.object(PROMOTE, "Git", return_value=fake):
            return PROMOTE.promote(self.root, release(), "fake-test-token")

    def test_only_current_validated_head_can_publish(self):
        fake = FakeGit(self.root)
        result = self.execute(fake)
        self.assertEqual(result["status"], "git-published")
        self.assertIn(("push", "--porcelain", "origin", "HEAD:refs/heads/master"), fake.commands)
        self.assertFalse(any("--force" in arg for command in fake.commands for arg in command))
        self.assertFalse(any("rebase" in command for command in fake.commands))

    def test_old_run_cannot_overwrite_new_head_or_rollback(self):
        fake = FakeGit(self.root, head=OTHER, parents=["d" * 40])
        self.assertEqual(self.execute(fake)["status"], "superseded")
        self.assertFalse(any(command[0] in {"add", "push", "checkout"} for command in fake.commands))
        self.assertEqual(self.path.read_text(), MANIFEST)

    def test_identical_existing_promotion_is_idempotent(self):
        fake = FakeGit(self.root, head=OTHER, parents=[SHA])
        self.assertEqual(self.execute(fake)["status"], "already-published")
        self.assertFalse(any(command[0] == "push" for command in fake.commands))

    def test_concurrent_commit_before_push_causes_skip(self):
        fake = FakeGit(self.root, remote_heads=[OTHER])
        self.assertEqual(self.execute(fake)["status"], "superseded")
        self.assertFalse(any(command[0] == "push" for command in fake.commands))

    def test_race_during_push_is_not_rebased_or_retried(self):
        fake = FakeGit(self.root, remote_heads=[SHA, OTHER], push_ok=False)
        self.assertEqual(self.execute(fake)["status"], "superseded")
        self.assertEqual(sum(command[0] == "push" for command in fake.commands), 1)

    def test_branch_protection_failure_is_not_reported_as_published(self):
        fake = FakeGit(self.root, remote_heads=[SHA, SHA], push_ok=False)
        with self.assertRaises(ValueError):
            self.execute(fake)


if __name__ == "__main__":
    unittest.main()
