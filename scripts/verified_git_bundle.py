"""Private, read-only transfer of an exact tested merge Git object.

A bundle is not an authorization, a release, or a public artifact. The producer
creates it in a disposable checkout without any remote credentials. The consumer
imports it into a *bare* throwaway repository; never checks out or executes
untrusted candidate content, and cannot push.
"""
import argparse
from contextlib import contextmanager
import hashlib
import json
import os
from pathlib import Path
import re
import subprocess
import sys
import tempfile


SHA = re.compile(r"^[0-9a-f]{40}$")
MAX_SIZE = 128 * 1024 * 1024
REF = "refs/heads/verified-v2-candidate"


class BundleBlocked(ValueError):
    pass


def git(*args, cwd=None, timeout=60, binary=False):
    result = subprocess.run(["git", *args], cwd=cwd, text=not binary,
                            capture_output=True, timeout=timeout, check=False)
    if result.returncode:
        raise BundleBlocked("Git object verification command failed: " + args[0])
    return result.stdout if binary else result.stdout.strip()


def checked_manifest(receipt):
    data = json.loads(Path(receipt).read_text(encoding="utf-8"))
    if not isinstance(data, dict):
        raise BundleBlocked("Receipt not a JSON object")
    for field in ("candidate_sha", "candidate_tree_sha", "fork_sha", "upstream_sha"):
        if not isinstance(data.get(field), str) or not SHA.fullmatch(data[field]):
            raise BundleBlocked("Malformed exact Git identity: " + field)
    if data.get("disposition") != "merge-candidate":
        raise BundleBlocked("No merge candidate to transport")
    if data.get("promotion_authorized") is not False or data.get("remote_write") is not False:
        raise BundleBlocked("Source receipt cannot authorize publication")
    return data


def digest_file(path):
    sha = hashlib.sha256()
    with Path(path).open("rb") as source:
        for part in iter(lambda: source.read(1024 * 1024), b""):
            sha.update(part)
    return sha.hexdigest()


def check_commit(repo, receipt):
    head = git("rev-parse", "--verify", receipt["candidate_sha"] + "^{commit}", cwd=repo)
    if head != receipt["candidate_sha"]:
        raise BundleBlocked("Imported candidate commit SHA mismatch")
    tree = git("rev-parse", receipt["candidate_sha"] + "^{tree}", cwd=repo)
    if tree != receipt["candidate_tree_sha"]:
        raise BundleBlocked("Imported candidate tree mismatch")
    parents = git("rev-list", "--parents", "-n", "1", head, cwd=repo).split()
    if parents != [head, receipt["fork_sha"], receipt["upstream_sha"]]:
        raise BundleBlocked("Imported merge parent order/identity mismatch")


def create_bundle(checkout, receipt_path, output):
    checkout = Path(checkout).resolve()
    output = Path(output)
    if not output.is_absolute():
        output = Path(os.getcwd()) / output
    output = output.resolve()
    if not checkout.is_dir() or not output.parent.is_dir() or output.exists():
        raise BundleBlocked("Invalid checkout or existing bundle output")
    data = checked_manifest(receipt_path)
    if git("rev-parse", "HEAD", cwd=checkout) != data["candidate_sha"]:
        raise BundleBlocked("Source HEAD changed after tests")
    if git("rev-parse", "HEAD^{tree}", cwd=checkout) != data["candidate_tree_sha"]:
        raise BundleBlocked("Source tree changed after tests")
    # Require clean tracked+untracked worktree except known untracked build cache:
    # build/test producers must not modify any tracked source file.
    if git("status", "--porcelain", "--untracked-files=no", cwd=checkout):
        raise BundleBlocked("Tracked source modified")
    check_commit(checkout, data)
    # Only a local temporary ref. Never writes to GitHub or an actual target branch.
    exists = subprocess.run(["git", "show-ref", "--verify", "--quiet", REF],
                            cwd=checkout, capture_output=True, check=False, timeout=10)
    if exists.returncode not in (1,):
        raise BundleBlocked("Temporary candidate ref exists or ref probe failed")
    try:
        git("update-ref", REF, data["candidate_sha"], cwd=checkout)
        git("bundle", "create", str(output), REF, cwd=checkout, timeout=120)
    finally:
        git("update-ref", "-d", REF, cwd=checkout)
    if not output.is_file() or output.stat().st_size < 100 or output.stat().st_size > MAX_SIZE:
        raise BundleBlocked("Bundle size out of bounds")
    data["git_bundle_sha256"] = digest_file(output)
    Path(receipt_path).write_text(json.dumps(data, indent=2, sort_keys=True) + "\n",
                                  encoding="utf-8")
    return data


@contextmanager
def open_verified_bundle(bundle, receipt_path, expected=None, release_trial=False):
    """Keep the exact, checked bare repository available until the caller exits."""
    bundle = Path(bundle).resolve()
    receipt = checked_manifest(receipt_path)
    if expected is not None:
        required = ("candidate_sha", "candidate_tree_sha", "fork_sha", "upstream_sha")
        if not isinstance(expected, dict) or set(expected) != set(required):
            raise BundleBlocked("Independent candidate identity fields missing")
        for field in required:
            value = expected.get(field)
            if not isinstance(value, str) or not SHA.fullmatch(value):
                raise BundleBlocked("Malformed independently prepared identity: " + field)
            if receipt[field] != value:
                raise BundleBlocked("Receipt differs from independently prepared identity: " + field)
    if not bundle.is_file() or bundle.is_symlink() or not 100 <= bundle.stat().st_size <= MAX_SIZE:
        raise BundleBlocked("Missing or oversized Git-object bundle")
    checksum = receipt.get("git_bundle_sha256")
    if not isinstance(checksum, str) or not re.fullmatch(r"[0-9a-f]{64}", checksum):
        raise BundleBlocked("Missing Git bundle checksum")
    if digest_file(bundle) != checksum:
        raise BundleBlocked("Git bundle checksum mismatch")
    with tempfile.TemporaryDirectory(prefix="romarr-v2-git-objects-") as temporary:
        bare = Path(temporary) / "repo.git"
        git("init", "--bare", "--initial-branch=main", str(bare))
        git("bundle", "verify", str(bundle), cwd=bare)
        heads = git("bundle", "list-heads", str(bundle), cwd=bare).splitlines()
        if heads != [receipt["candidate_sha"] + " " + REF]:
            raise BundleBlocked("Bundle advertises unexpected Git refs")
        git("fetch", "--no-tags", str(bundle), REF, cwd=bare, timeout=120)
        if git("rev-parse", "FETCH_HEAD", cwd=bare) != receipt["candidate_sha"]:
            raise BundleBlocked("Fetched bundle ref does not match candidate")
        check_commit(bare, receipt)
        git("fsck", "--strict", "--no-reflogs", cwd=bare, timeout=120)
        if release_trial:
            from scripts.release_trial import assess_release_trial

            trial = assess_release_trial(receipt, lambda *args, **options: git(*args, cwd=bare, **options))
            receipt = {**receipt, **trial}
        yield bare, receipt


def inspect_bundle(bundle, receipt_path, expected=None, release_trial=False):
    with open_verified_bundle(bundle, receipt_path, expected, release_trial) as (_, receipt):
        return receipt


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("mode", choices=("package", "verify"))
    parser.add_argument("--source")
    parser.add_argument("--receipt", required=True)
    parser.add_argument("--bundle", required=True)
    parser.add_argument("--expected-candidate")
    parser.add_argument("--expected-tree")
    parser.add_argument("--expected-fork")
    parser.add_argument("--expected-upstream")
    args = parser.parse_args()
    try:
        if args.mode == "package":
            if not args.source:
                raise BundleBlocked("Package mode requires exact source checkout")
            info = create_bundle(args.source, args.receipt, args.bundle)
        else:
            values = (args.expected_candidate, args.expected_tree,
                      args.expected_fork, args.expected_upstream)
            if not all(isinstance(value, str) and SHA.fullmatch(value) for value in values):
                raise BundleBlocked("Independent GitHub job-output identities required")
            expected = dict(zip(
                ("candidate_sha", "candidate_tree_sha", "fork_sha", "upstream_sha"),
                values,
            ))
            info = inspect_bundle(args.bundle, args.receipt, expected=expected)
    except (OSError, ValueError, subprocess.TimeoutExpired, subprocess.SubprocessError) as error:
        print("BLOCKED: exact Git-object transport: " + str(error))
        sys.exit(2)
    print("PASS: exact private Git candidate object/tree/parent verification")
    print("Candidate:", info["candidate_sha"])
    print("Source tree:", info["candidate_tree_sha"])
    print("No remote writes; no source code execution; no promotion authorization")


if __name__ == "__main__":
    main()
