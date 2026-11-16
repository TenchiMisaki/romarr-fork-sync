#!/usr/bin/env python3
"""Verify and safely extract a staged ROMarr Git-tree archive.

The archive and receipt are private staging artifacts, not promotion approval.
No GitHub access, remote writes, or secrets are required.
"""
import argparse
import hashlib
import json
import re
import tarfile
from pathlib import Path
import sys

SHA = re.compile(r"^[0-9a-f]{40}$")
SHA256 = re.compile(r"^[0-9a-f]{64}$")


def verify(bundle, receipt, dest):
    """Return verified metadata after strict archive identity and path checks."""
    bundle, receipt, dest = Path(bundle), Path(receipt), Path(dest)
    if not bundle.is_file() or not receipt.is_file():
        raise ValueError("Missing archive or receipt")
    if dest.exists():
        raise ValueError("Destination exists; no overwrite permitted")
    if not dest.parent.is_dir():
        raise ValueError("Destination parent missing")
    data = json.loads(receipt.read_text(encoding="utf-8"))
    for name in ("upstream_sha", "fork_sha", "candidate_sha", "candidate_tree_sha"):
        if not isinstance(data.get(name), str) or not SHA.fullmatch(data[name]):
            raise ValueError("Missing or malformed candidate identity: " + name)
    expected_digest = data.get("archive_sha256")
    if not isinstance(expected_digest, str) or not SHA256.fullmatch(expected_digest):
        raise ValueError("Missing archive digest")
    if data.get("remote_write") is not False or data.get("promotion_authorized") is not False:
        raise ValueError("Staging receipt unexpectedly grants write authority")
    hashed = hashlib.sha256()
    with bundle.open("rb") as handle:
        for block in iter(lambda: handle.read(1024 * 1024), b""):
            hashed.update(block)
    if hashed.hexdigest() != expected_digest:
        raise ValueError("Archive SHA256 mismatch")
    with tarfile.open(bundle, "r:*") as tar:
        members = tar.getmembers()
        if not members or len(members) > 2000:
            raise ValueError("Unexpected archive member count")
        total_size = 0
        seen_paths = set()
        seen_casefolded_paths = set()
        for entry in members:
            # Archive member names use forward slashes on every platform.
            # Reject backslashes rather than interpreting them differently on Windows.
            if "\\" in entry.name:
                raise ValueError("Unsafe archive member separator")
            path = Path(entry.name)
            if path.is_absolute() or ".." in path.parts or not (entry.isdir() or entry.isfile()):
                raise ValueError("Unsafe archive member or link")
            normalized = "/".join(part for part in entry.name.split("/") if part not in ("", "."))
            if not normalized or normalized in seen_paths or normalized.casefold() in seen_casefolded_paths:
                raise ValueError("Duplicate or empty archive member path")
            seen_paths.add(normalized)
            seen_casefolded_paths.add(normalized.casefold())
            total_size += entry.size
            if total_size > 500 * 1024 * 1024:
                raise ValueError("Archive uncompressed size exceeds staging bound")
        dest.mkdir(parents=False, exist_ok=False)
        tar.extractall(dest, filter="data")
    if not (dest / "romarr" / "app.py").is_file() or not (dest / "requirements.txt").is_file():
        raise ValueError("Source archive missing required ROMarr files")
    return data


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--bundle", required=True)
    parser.add_argument("--receipt", required=True)
    parser.add_argument("--dest", required=True)
    args = parser.parse_args()
    try:
        result = verify(args.bundle, args.receipt, args.dest)
    except (OSError, ValueError, tarfile.TarError, json.JSONDecodeError) as exc:
        print("BLOCKED: candidate artifact verification failed: " + type(exc).__name__ + ": " + str(exc))
        sys.exit(2)
    print("PASS: source archive checksum, containment, and read-only manifest verified")
    print("Candidate tree: " + result["candidate_tree_sha"])
    print("Candidate parents: " + result["fork_sha"] + " + " + result["upstream_sha"])
    print("Promotion authorized: NO")


if __name__ == "__main__":
    main()
