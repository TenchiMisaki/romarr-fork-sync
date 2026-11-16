#!/usr/bin/env python3
"""Read-only Git-object path preflight for a possible fork-main fast-forward.

Inspects every outgoing commit tree, including paths deleted before the tip.
This is NOT a secret scan, source attestation, approval, or publication gate.
"""
import argparse
import datetime as dt
import os
from pathlib import Path
import re
import selectors
import subprocess
import sys
import time

SHA = re.compile(r"[0-9a-f]{40}\Z")
MAX_COMMITS = 1000
MAX_RECORDS = 100000
MAX_CHANGED = 10000
MAX_STDOUT = 8 * 1024 * 1024
MAX_STDERR = 64 * 1024
SENSITIVE_NAMES = frozenset((
    ".gitmodules", ".gitattributes", ".gitleaksignore", "id_rsa",
    "id_ed25519", "credentials.json", "secrets.json", "secrets.yaml",
    "secrets.yml", "kubeconfig",
))
SENSITIVE_EXT = (".pem", ".key", ".p12", ".pfx", ".kdbx", ".ovpn")
REVIEW_DIRS = frozenset(("homelab", "project-knowledge", "private-data"))


class PreflightBlocked(ValueError):
    """Invalid source graph or introduced file requiring human review."""


def git(source, *args):
    """Read bounded Git output without source writes or lazy object fetches."""
    env = {
        "PATH": os.environ.get("PATH", ""),
        "HOME": "/nonexistent",
        "GIT_CONFIG_NOSYSTEM": "1",
        "GIT_CONFIG_GLOBAL": "/dev/null",
        "GIT_TERMINAL_PROMPT": "0",
        "GIT_NO_REPLACE_OBJECTS": "1",
        "GIT_NO_LAZY_FETCH": "1",
    }
    command = ["git", "--no-replace-objects", "-c", "core.hooksPath=/dev/null", *args]
    process = None
    try:
        process = subprocess.Popen(
            command, cwd=source, env=env, stdin=subprocess.DEVNULL,
            stdout=subprocess.PIPE, stderr=subprocess.PIPE,
        )
        output = bytearray()
        stderr_bytes = 0
        records = 0
        deadline = time.monotonic() + 90
        with selectors.DefaultSelector() as selector:
            selector.register(process.stdout, selectors.EVENT_READ, "stdout")
            selector.register(process.stderr, selectors.EVENT_READ, "stderr")
            while selector.get_map():
                remaining = deadline - time.monotonic()
                if remaining <= 0:
                    raise PreflightBlocked("Local Git inspection timed out")
                for key, _ in selector.select(timeout=remaining):
                    chunk = os.read(key.fileobj.fileno(), 65536)
                    if not chunk:
                        selector.unregister(key.fileobj)
                        continue
                    if key.data == "stderr":
                        stderr_bytes += len(chunk)
                        if stderr_bytes > MAX_STDERR:
                            raise PreflightBlocked("Local Git diagnostic output too large")
                        continue
                    if len(output) + len(chunk) > MAX_STDOUT:
                        raise PreflightBlocked("Local Git output exceeds memory limit")
                    records += chunk.count(b"\0") if args[0] == "ls-tree" else (
                        chunk.count(b"\n") if args[0] == "rev-list" else 0
                    )
                    if records > (MAX_RECORDS if args[0] == "ls-tree" else MAX_COMMITS):
                        raise PreflightBlocked("Local Git record count exceeds limit")
                    output.extend(chunk)
        remaining = deadline - time.monotonic()
        if remaining <= 0 or process.wait(timeout=remaining) != 0:
            raise PreflightBlocked("Local Git identity/ancestry check failed")
        return bytes(output)
    except (OSError, subprocess.SubprocessError):
        raise PreflightBlocked("Local Git collection unavailable") from None
    finally:
        if process is not None:
            if process.poll() is None:
                process.kill()
                process.wait(timeout=5)
            for stream in (process.stdout, process.stderr):
                if stream is not None:
                    stream.close()


def tree(source, revision):
    """Return an exact, bounded raw-path Git tree without executing source."""
    items = git(source, "ls-tree", "-r", "-z", "--full-tree", revision)
    rows = items.split(b"\0")
    if rows[-1:] != [b""] and items:
        raise PreflightBlocked("Malformed Git tree bytes")
    entries = {}
    for record in rows[:-1]:
        if len(entries) >= MAX_RECORDS:
            raise PreflightBlocked("Git tree exceeds record limit")
        meta, separator, path = record.partition(b"\t")
        parts = meta.split(b" ")
        if (not separator or not path or len(parts) != 3
                or not SHA.fullmatch(parts[2].decode("ascii", "replace"))):
            raise PreflightBlocked("Malformed Git tree entry")
        if path in entries:
            raise PreflightBlocked("Duplicate Git tree path")
        entries[path] = tuple(parts)
    return entries


def inspect_path(raw, metadata, *, new_file):
    """Block introduced sensitive paths, nonregular files and new executables."""
    try:
        path = raw.decode("utf-8", "strict")
    except UnicodeError:
        raise PreflightBlocked("Outgoing path has unsupported encoding") from None
    parts = path.split("/")
    if (len(raw) > 1024 or path.startswith("/") or any(
            not p or p in (".", "..") for p in parts)
            or any(ord(c) < 32 or ord(c) == 127 or c == "\\" for c in path)):
        raise PreflightBlocked("Outgoing path contains unsafe characters")
    mode, kind, _oid = metadata
    if kind != b"blob" or mode not in (b"100644", b"100755"):
        raise PreflightBlocked("Outgoing symlink, submodule or unusual file mode")
    name = parts[-1].lower()
    lower_parts = [part.lower() for part in parts]
    if (name in SENSITIVE_NAMES or name == ".env" or name.startswith(".env.")
            or name.endswith(SENSITIVE_EXT)
            or any(part in REVIEW_DIRS for part in lower_parts)
            or lower_parts[:2] == [".github", "workflows"]
            or mode == b"100755"):
        raise PreflightBlocked("Sensitive or privileged outgoing path requires review")
    if new_file and name.endswith((".sh", ".ps1", ".exe", ".dll", ".so")):
        raise PreflightBlocked("New executable/source deployment file requires review")


def inspect(source, before, after):
    """Inspect changed raw Git paths in all outgoing commit trees."""
    if not isinstance(before, str) or not SHA.fullmatch(before):
        raise PreflightBlocked("Invalid expected fork head")
    if not isinstance(after, str) or not SHA.fullmatch(after) or before == after:
        raise PreflightBlocked("Invalid expected upstream head")
    source = Path(source).resolve()
    if not source.is_dir():
        raise PreflightBlocked("Git source directory unavailable")
    head = git(source, "rev-parse", "--verify", "HEAD^{commit}").decode("ascii").strip()
    if head != after:
        raise PreflightBlocked("Local checkout head differs from expected upstream")
    if git(source, "rev-parse", "--is-shallow-repository").strip() != b"false":
        raise PreflightBlocked("Shallow or unverifiable Git history")
    git(source, "merge-base", "--is-ancestor", before, after)
    commits = git(source, "rev-list", "--reverse", before + ".." + after).splitlines()
    if (not commits or len(commits) > MAX_COMMITS or any(
            not SHA.fullmatch(c.decode("ascii", "replace")) for c in commits)):
        raise PreflightBlocked("Outgoing commit graph unavailable or too large")
    baseline = tree(source, before)
    baseline_workflows = {p for p in baseline if p.startswith(b".github/workflows/")}
    seen = set()
    inspected = 0
    for commit in commits:
        current = tree(source, commit.decode("ascii"))
        if not baseline_workflows.issubset(current):
            raise PreflightBlocked("Outgoing workflow deletion requires review")
        # A restricted baseline path can be removed and later restored, so
        # inspect its deletion in EVERY outgoing tree, not just the final tip.
        # Ordinary deleted files remain permitted; inspect_path applies the
        # same sensitive-name/mode rules used for outgoing modifications.
        for deleted_path in baseline.keys() - current.keys():
            inspect_path(deleted_path, baseline[deleted_path], new_file=False)
        for path, metadata in current.items():
            inspected += 1
            if inspected > MAX_RECORDS:
                raise PreflightBlocked("Outgoing tree traversal exceeds limit")
            if metadata == baseline.get(path):
                continue
            key = (path, metadata)
            if key not in seen:
                if len(seen) >= MAX_CHANGED:
                    raise PreflightBlocked("Too many changed historical paths")
                inspect_path(path, metadata, new_file=path not in baseline)
                seen.add(key)
    return {"commits": len(commits), "changed_file_versions": len(seen)}


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--source", required=True)
    parser.add_argument("--before", required=True)
    parser.add_argument("--after", required=True)
    args = parser.parse_args()
    started = time.monotonic()
    print("================ PREFLIGHT CHECK ================", flush=True)
    print("Script: check_fast_forward_tree.py", flush=True)
    print("Expected: read-only Git checkout; no write token, no GitHub publishing", flush=True)
    print("Detected GitHub repo: " + os.getenv("GITHUB_REPOSITORY", "<local>"), flush=True)
    print("Source: " + args.source, flush=True)
    print("Local start: " + dt.datetime.now().astimezone().isoformat(), flush=True)
    try:
        if os.getenv("GITHUB_ACTIONS") == "true" and os.getenv("GITHUB_REPOSITORY") != "TenchiMisaki/romarr-fork-sync":
            raise PreflightBlocked("Wrong GitHub Actions repository")
        result = inspect(args.source, args.before, args.after)
        print("PASS: outgoing Git path/mode preflight " + str(result), flush=True)
        print("NOT TESTED: scanner, privacy approval, publisher, branch rules", flush=True)
        return 0
    except (PreflightBlocked, UnicodeError) as error:
        print("BLOCKED: " + str(error), flush=True)
        return 2
    finally:
        print("================ DIAGNOSTIC FINISH ================", flush=True)
        print("Local finish: " + dt.datetime.now().astimezone().isoformat(), flush=True)
        print("Elapsed seconds: " + str(round(time.monotonic() - started, 2)), flush=True)


if __name__ == "__main__":
    sys.exit(main())
