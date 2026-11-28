#!/usr/bin/env python3
"""Bind the scanned OCI index to the immutable GHCR release descriptor."""

import argparse
import hashlib
import json
import os
from pathlib import Path
import re
import tarfile

INDEX_TYPES = {
    "application/vnd.oci.image.index.v1+json",
    "application/vnd.docker.distribution.manifest.list.v2+json",
}
PLATFORMS = ["linux/amd64", "linux/arm64"]


def validate_index(raw, expected=None):
    digest = "sha256:" + hashlib.sha256(raw).hexdigest()
    if expected is not None and digest != expected:
        raise ValueError("Registry digest differs from the exact scanned image; refusing to reuse the commit tag.")
    index = json.loads(raw)
    if index.get("mediaType") not in INDEX_TYPES or index.get("schemaVersion") != 2:
        raise ValueError("A multi-architecture OCI index is required.")
    platforms = []
    for descriptor in index.get("manifests", []):
        platform = descriptor.get("platform", {})
        if platform.get("os") == platform.get("architecture") == "unknown":
            continue  # BuildKit attestations, not additional runnable platforms.
        platforms.append(platform.get("os", "") + "/" + platform.get("architecture", ""))
    if sorted(platforms) != PLATFORMS:
        raise ValueError("Exactly linux/amd64 and linux/arm64 must be present and scanned.")
    return digest


def archive_digest(path):
    # Buildx OCI exports point index.json at a single image index blob. Read
    # only that blob; never extract archive paths into the runner filesystem.
    with tarfile.open(path) as archive:
        index = json.load(archive.extractfile("index.json"))
        descriptors = index.get("manifests", [])
        if len(descriptors) != 1 or descriptors[0].get("mediaType") not in INDEX_TYPES:
            raise ValueError("Ambiguous OCI archive root; refusing to select a different platform or tag.")
        descriptor = descriptors[0]
        digest = descriptor.get("digest", "")
        if not re.fullmatch(r"sha256:[a-f0-9]{64}", digest):
            raise ValueError("Invalid OCI index digest.")
        raw = archive.extractfile("blobs/" + digest.replace(":", "/")).read()
        return validate_index(raw, digest)


def release_descriptor(digest):
    if not re.fullmatch(r"sha256:[a-f0-9]{64}", digest):
        raise ValueError("Invalid release digest.")
    repository = os.environ["GITHUB_REPOSITORY"]
    commit = os.environ["GITHUB_SHA"]
    if not re.fullmatch(r"[a-f0-9]{40}", commit):
        raise ValueError("A full commit SHA is required.")
    return {
        "repository": repository,
        "commit": commit,
        "image": "ghcr.io/" + repository.lower(),
        "digest": digest,
        "platforms": PLATFORMS,
        "ci_run_id": os.environ["GITHUB_RUN_ID"],
        "ci_run_attempt": os.environ["GITHUB_RUN_ATTEMPT"],
        "security_gate": "passed",
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="operation", required=True)
    archive = sub.add_parser("archive")
    archive.add_argument("path", type=Path)
    verify = sub.add_parser("verify-manifest")
    verify.add_argument("path", type=Path)
    verify.add_argument("expected")
    release = sub.add_parser("release")
    release.add_argument("digest")
    release.add_argument("output", type=Path)
    args = parser.parse_args()
    if args.operation == "archive":
        digest = archive_digest(args.path)
        with open(os.environ["GITHUB_OUTPUT"], "a") as output:
            output.write("digest=" + digest + "\n")
        print("Scanned multi-architecture index: " + digest)
    elif args.operation == "verify-manifest":
        print("Verified registry index: " + validate_index(args.path.read_bytes(), args.expected))
    else:
        args.output.parent.mkdir(parents=True, exist_ok=True)
        args.output.write_text(json.dumps(release_descriptor(args.digest), indent=2) + "\n")


if __name__ == "__main__":
    try:
        main()
    except (ValueError, KeyError, TypeError, OSError, tarfile.TarError) as error:
        raise SystemExit(str(error)) from None
