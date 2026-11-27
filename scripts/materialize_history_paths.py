#!/usr/bin/env python3
"""Export historical Git blob paths for a second, path-aware trusted scan.

Complements (never replaces) the SHA-named raw-blob scan. Historical paths
come from each outgoing commit's Git tree, not candidate-controlled manifests.
Every known outgoing blob must be represented at least once. No Git hooks or
source code are executed, and invalid or oversized inventories fail closed.
"""
import argparse
import json
from pathlib import Path
import re
import shutil
import subprocess
import sys

if __package__:
    from .materialize_history_blobs import SHA, MAX_TOTAL, git_env, run
else:
    from materialize_history_blobs import SHA, MAX_TOTAL, git_env, run

MAX_ALIASES = 10000
MAX_COMMITS = 1000
MAX_PATH_BYTES = 1024

# Precisely the five path-restricted rules in the pinned Gitleaks v8.30.1
# default config (Git blob 256f64790ea6d954f0041024be2938089ae1e7a7).
# The SHA-named raw scan already checks every outgoing blob independently.
# This second pass requires coverage only for paths that can activate rules
# the raw OID.txt scan cannot. Update this inventory when upgrading the
# pinned scanner image/configuration; do not silently broaden exclusions.
PATH_RESTRICTED_RULES = {
    "freemius-secret-key": re.compile(r"\.php$", re.IGNORECASE),
    "hashicorp-tf-password": re.compile(r"\.(?:tf|hcl)$", re.IGNORECASE),
    "kubernetes-secret-yaml": re.compile(r"\.ya?ml$", re.IGNORECASE),
    "nuget-config-password": re.compile(r"nuget\.config$", re.IGNORECASE),
    "pkcs12-file": re.compile(r"(?:^|/)[^/]+\.p(?:12|fx)$", re.IGNORECASE),
}


def has_path_restricted_rule(path):
    return any(pattern.search(path) for pattern in PATH_RESTRICTED_RULES.values())


def checked_path(raw):
    if not raw or len(raw) > MAX_PATH_BYTES:
        raise ValueError("Invalid historical Git path length")
    try:
        value = raw.decode("utf-8", errors="strict")
    except UnicodeError as error:
        raise ValueError("Historical path is not UTF-8") from error
    segments = value.split("/")
    if (value.startswith("/") or any(
            not part or part in (".", "..", ".git") for part in segments)
            or any(ord(ch) < 32 or ord(ch) == 127 or ch == "\\" for ch in value)):
        raise ValueError("Unsupported historical Git path")
    return value


def historical_aliases(source, base, head, known):
    if not SHA.fullmatch(base) or not SHA.fullmatch(head):
        raise ValueError("Invalid pinned commit identity")
    if run(source, "rev-parse", "--verify", "HEAD^{commit}").strip() != head:
        raise ValueError("Candidate tip changed")
    commits = run(source, "rev-list", "--reverse", base + ".." + head).splitlines()
    if not commits or len(commits) > MAX_COMMITS or any(
            not SHA.fullmatch(commit) for commit in commits):
        raise ValueError("Invalid outgoing commit traversal")
    aliases = set()
    observed = set()
    for commit in commits:
        entries = subprocess.run(
            ["git", "--no-replace-objects", "ls-tree", "-r", "-z", "--full-tree", commit],
            cwd=source, env=git_env(), capture_output=True, check=True, timeout=90,
        ).stdout
        if entries and not entries.endswith(b"\0"):
            raise ValueError("Malformed historical Git tree inventory")
        for entry in entries.split(b"\0")[:-1]:
            meta, separator, raw_path = entry.partition(b"\t")
            fields = meta.split(b" ")
            if not separator or len(fields) != 3 or len(fields[2]) != 40:
                raise ValueError("Malformed historical Git tree record")
            if fields[1] != b"blob":
                if fields[1] != b"commit":
                    raise ValueError("Unexpected historical Git object type")
                continue
            oid = fields[2].decode("ascii")
            if oid not in known:
                continue
            path = checked_path(raw_path)
            observed.add(oid)
            if has_path_restricted_rule(path):
                aliases.add((oid, path))
                if len(aliases) > MAX_ALIASES:
                    raise ValueError("Historical path alias count exceeds safe limit")
    # Every raw blob must still appear in a checked historical Git tree.
    # Only the subset eligible for a filename-dependent default rule needs
    # path-aware rescanning; the strict raw scan covers all other contents.
    if observed != known:
        raise ValueError("Historical Git tree coverage is incomplete")
    return sorted(aliases)


def export_paths(source, base, head, raw_dir, raw_manifest, dest, manifest):
    source, raw_dir, raw_manifest = Path(source).resolve(), Path(raw_dir), Path(raw_manifest)
    dest, manifest = Path(dest), Path(manifest)
    if (not source.is_dir() or not raw_dir.is_dir() or not raw_manifest.is_file()
            or dest.exists() or manifest.exists()
            or not dest.parent.is_dir() or not manifest.parent.is_dir()):
        raise ValueError("Invalid or preexisting historical scan inputs/outputs")
    raw = json.loads(raw_manifest.read_text(encoding="utf-8"))
    if raw.get("head") != head or not isinstance(raw.get("blobs"), list):
        raise ValueError("Raw blob manifest identity mismatch")
    known = {}
    for record in raw["blobs"]:
        if (not isinstance(record, dict) or not isinstance(record.get("oid"), str)
                or not SHA.fullmatch(record["oid"])
                or type(record.get("line")) is not int or record["line"] < 2
                or record["oid"] in known):
            raise ValueError("Invalid raw blob manifest")
        known[record["oid"]] = record["line"]
    aliases = historical_aliases(source, base, head, set(known))
    dest.mkdir(mode=0o700)
    inventory = []
    used = 0
    for alias_index, (oid, path) in enumerate(aliases):
        original = raw_dir / (oid + ".txt")
        if not original.is_file() or original.is_symlink():
            raise ValueError("Raw historical blob missing")
        used += original.stat().st_size
        if used > MAX_TOTAL:
            raise ValueError("Historical path scan exceeds byte limit")
        # Every alias owns a separate namespace: a historical file can later
        # become a directory (e.g., settings.tf -> settings.tf/child.tf).
        alias_rel = oid + "/" + str(alias_index) + "/" + path
        target = dest / alias_rel
        target.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
        # Each target is created exactly once; existing paths and type conflicts block.
        with original.open("rb") as src, target.open("xb") as dst:
            shutil.copyfileobj(src, dst, length=1024 * 1024)
        if target.stat().st_size != original.stat().st_size:
            raise ValueError("Historical path scan copy mismatch")
        inventory.append({"oid": oid, "file": alias_rel, "line": known[oid]})
    with manifest.open("x", encoding="utf-8") as stream:
        json.dump({"head": head, "blobs": inventory}, stream, sort_keys=True)
        stream.write("\n")
    print("PASS: exported %d path-rule-eligible aliases from %d raw outgoing blobs" % (
        len(inventory), len(known)))
    print("No source filenames or blob contents were logged")


def main():
    parser = argparse.ArgumentParser()
    for flag in ("source", "base", "head", "raw-dir", "raw-manifest", "dest", "manifest"):
        parser.add_argument("--" + flag, required=True)
    args = parser.parse_args()
    try:
        export_paths(args.source, args.base, args.head, args.raw_dir, args.raw_manifest,
                     args.dest, args.manifest)
    except (ValueError, OSError, subprocess.SubprocessError, json.JSONDecodeError) as error:
        print("BLOCKED: original-path history scan export failed: " + type(error).__name__)
        sys.exit(2)


if __name__ == "__main__":
    main()
