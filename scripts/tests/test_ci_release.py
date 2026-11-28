import hashlib
import importlib.util
import io
import json
from pathlib import Path
import tarfile
import tempfile
import unittest

spec = importlib.util.spec_from_file_location("ci_release", Path(__file__).parents[1] / "ci-release.py")
release = importlib.util.module_from_spec(spec)
spec.loader.exec_module(release)


def index(platforms):
    return json.dumps({
        "schemaVersion": 2,
        "mediaType": "application/vnd.oci.image.index.v1+json",
        "manifests": [{"platform": {"os": p.split("/")[0], "architecture": p.split("/")[1]}} for p in platforms],
    }).encode()


class ReleaseTests(unittest.TestCase):
    def test_digest_binds_exact_multiarch_bytes(self):
        raw = index(["linux/arm64", "linux/amd64", "unknown/unknown"])
        digest = "sha256:" + hashlib.sha256(raw).hexdigest()
        self.assertEqual(release.validate_index(raw, digest), digest)
        with self.assertRaises(ValueError):
            release.validate_index(raw, "sha256:" + "0" * 64)

    def test_unscanned_or_missing_architectures_are_rejected(self):
        for platforms in (["linux/arm64"], ["linux/amd64", "linux/arm64", "linux/386"], ["linux/amd64", "linux/arm64", "linux/arm64"]):
            with self.subTest(platforms=platforms), self.assertRaises(ValueError):
                release.validate_index(index(platforms))

    def test_archive_reads_only_content_addressed_root(self):
        raw = index(["linux/amd64", "linux/arm64"])
        digest = "sha256:" + hashlib.sha256(raw).hexdigest()
        root = json.dumps({"manifests": [{"mediaType": "application/vnd.oci.image.index.v1+json", "digest": digest}]}).encode()
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "image.tar"
            with tarfile.open(path, "w") as archive:
                for name, data in (("index.json", root), ("blobs/" + digest.replace(":", "/"), raw)):
                    info = tarfile.TarInfo(name)
                    info.size = len(data)
                    archive.addfile(info, io.BytesIO(data))
            self.assertEqual(release.archive_digest(path), digest)

    def test_single_platform_manifest_is_rejected(self):
        with self.assertRaises(ValueError):
            release.validate_index(b'{"schemaVersion":2,"mediaType":"application/vnd.oci.image.manifest.v1+json"}')
