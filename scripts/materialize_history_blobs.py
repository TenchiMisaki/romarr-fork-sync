#!/usr/bin/env python3
"""Fail-closed export of every new reachable Git blob for trusted content scanning.

This reads the pinned candidate's Git object graph, not diff text or attributes.
Only regular, SHA-named files are created outside the source checkout; original
filenames, source hooks and candidate code are never executed.
"""
import argparse
import hashlib
import json
import os
from pathlib import Path
import re
import subprocess
import sys

SHA = re.compile(r"[0-9a-f]{40}\Z")
MAX_BLOB = 64 * 1024 * 1024
MAX_TOTAL = 512 * 1024 * 1024


def git_env():
    # Do not let caller-controlled Git repository/index/object-store overrides
    # redirect this trust-boundary traversal to another repository.
    return {key: value for key, value in os.environ.items()
            if not key.startswith("GIT_")} | {"GIT_NO_REPLACE_OBJECTS": "1"}


def run(source, *args, input_text=None):
    return subprocess.run(
        ["git", "--no-replace-objects", *args], cwd=source, env=git_env(),
        input=input_text, capture_output=True, text=True, timeout=120, check=True,
    ).stdout


def enumerate_blobs(source, base, head):
    if not SHA.fullmatch(base) or not SHA.fullmatch(head):
        raise ValueError("Invalid pinned Git SHA")
    actual = run(source, "rev-parse", "--verify", "HEAD^{commit}").strip()
    if actual != head:
        raise ValueError("Candidate HEAD does not match pinned SHA")
    subprocess.run(["git", "--no-replace-objects", "merge-base", "--is-ancestor",
                    base, head], cwd=source, env=git_env(),
                   capture_output=True, timeout=30, check=True)
    object_lines = run(source, "rev-list", "--objects", "--no-object-names",
                       base + ".." + head).splitlines()
    if not object_lines or any(not SHA.fullmatch(line) for line in object_lines):
        raise ValueError("Incomplete or malformed outgoing Git object inventory")
    if len(object_lines) != len(set(object_lines)):
        raise ValueError("Duplicate outgoing Git object identity")
    metadata = run(source, "cat-file", "--batch-check=%(objectname) %(objecttype) %(objectsize)",
                   input_text="\n".join(object_lines) + "\n").splitlines()
    if len(metadata) != len(object_lines):
        raise ValueError("Incomplete Git object metadata")
    blobs = []
    for expected, row in zip(object_lines, metadata):
        fields = row.split()
        if len(fields) != 3 or fields[0] != expected or fields[1] not in (
                "commit", "tree", "blob") or not fields[2].isdecimal():
            raise ValueError("Unexpected Git object type or identity")
        if fields[1] == "blob":
            size = int(fields[2])
            if size > MAX_BLOB:
                raise ValueError("Git blob exceeds scan limit; fail closed")
            blobs.append((expected, size))
    if sum(size for _, size in blobs) > MAX_TOTAL:
        raise ValueError("Outgoing Git blob scan limit exceeded")
    return blobs


def export(source, base, head, dest, manifest):
    source, dest, manifest = Path(source).resolve(), Path(dest), Path(manifest)
    if (not source.is_dir() or dest.exists() or not dest.parent.is_dir()
            or manifest.exists() or not manifest.parent.is_dir()):
        raise ValueError("Invalid source or preexisting blob scan output")
    blobs = enumerate_blobs(source, base, head)
    dest.mkdir(mode=0o700)
    inventory = []
    for oid, size in blobs:
        target = dest / (oid + ".txt")
        with target.open("xb") as stream:
            subprocess.run(["git", "--no-replace-objects", "cat-file", "blob", oid],
                           cwd=source, env=git_env(), stdout=stream,
                           stderr=subprocess.PIPE, timeout=90, check=True)
        if target.stat().st_size != size:
            raise ValueError("Extracted Git blob size mismatch")
        # A known synthetic token at the END proves the pinned scanner actually
        # processed this specific blob. MIME/archive-skipped inputs have no
        # canary finding and are rejected even if the scanner exits zero.
        line = 2
        with target.open("rb") as stream:
            for chunk in iter(lambda: stream.read(1024 * 1024), b""):
                line += chunk.count(b"\n")
        token = hashlib.sha256(("ROMARR-v2-scan:" + oid).encode("ascii")).hexdigest()[:36]
        with target.open("ab") as stream:
            stream.write(b"\nhistory_scan_canary = ghp_" + token.encode("ascii") + b"\n")
        inventory.append({"oid": oid, "line": line})
    # Scanner report and inventory stay outside the scanning mount.
    with manifest.open("x", encoding="utf-8") as stream:
        json.dump({"head": head, "blobs": inventory}, stream, sort_keys=True)
        stream.write("\n")
    print("PASS: exported %d unique reachable outgoing Git blobs for trusted scan" % len(blobs))
    print("Source HEAD: " + head)
    print("Blob scan coverage: requires one distinct scanner canary finding per blob")
    print("Original paths and blob contents: not logged")


def main():
    parser = argparse.ArgumentParser()
    for flag in ("source", "base", "head", "dest", "manifest"):
        parser.add_argument("--" + flag, required=True)
    args = parser.parse_args()
    try:
        export(args.source, args.base, args.head, args.dest, args.manifest)
    except (OSError, ValueError, subprocess.SubprocessError) as error:
        print("BLOCKED: outgoing history blob export failed: " + type(error).__name__)
        sys.exit(2)


if __name__ == "__main__":
    main()
