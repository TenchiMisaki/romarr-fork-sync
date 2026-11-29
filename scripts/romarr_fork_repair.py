"""Recognize and replay an approved ROMarr fork repair without checking out source."""
from __future__ import annotations

import argparse
import json
import os
from pathlib import Path
import re
import subprocess
import tempfile

FORK = "https://github.com/TenchiMisaki/romarr.git"
UPSTREAM = "https://github.com/BlizzHacker/romarr.git"
REF = "refs/heads/main"
APPROVED_REPAIR = "4d37f9c405629edb4bcfda88395d37406bdfa3cc"
APPROVED_UPSTREAM = "09ea7ae261a33f0d98bcd1f895bfd4941681ff9d"
NAS_PATH = ".github/workflows/nas-packages.yml"
RULE = "nas-workflow-isolation-v1"
SYNC_NAS_BLOB = "3cc2aa8c2caabda6ca276c0859b90b119d2eb1a4"
STAGE_BLOBS = (
    "a2b2a1cd906b67a67fbfcf3874c903468dc8dca9",
    "cb798d14eeb5b44d66eecda671819cfd4bcac5e1",
    "f2777f4ab051f931e45321dd2da14482b13c292e",
)
BEFORE = {
    NAS_PATH: STAGE_BLOBS[1],
    ".github/workflows/nas-candidate.yml": "c8d14265f962a9a1bca9273d325e9da430d0987d",
    ".github/workflows/fork-nas-smoke.yml": None,
}
AFTER = {
    NAS_PATH: "15d1ba8ae4cd99d68cc83ecaa31aac894443b323",
    ".github/workflows/nas-candidate.yml": "222eefe1d17dab701b09df02f594021a5e3654d3",
    ".github/workflows/fork-nas-smoke.yml": "eed2046a6ab0f7eba396ccab4dbaee98a00313c0",
}
SHA = re.compile(r"[0-9a-f]{40}\Z")
MESSAGE = "fix(ci): isolate fork NAS smoke checks from upstream packaging"


class Blocked(RuntimeError):
    """Missing, unexpected, or changing evidence."""


def git(repo, *args, allow=(), env_extra=None, payload=None):
    env = {
        "PATH": os.defpath, "HOME": str(repo), "XDG_CONFIG_HOME": str(repo),
        "GIT_CONFIG_NOSYSTEM": "1", "GIT_CONFIG_GLOBAL": os.devnull,
        "GIT_TERMINAL_PROMPT": "0", "GIT_NO_REPLACE_OBJECTS": "1",
        "GIT_LFS_SKIP_PUSH": "1", "LC_ALL": "C",
    }
    env.update(env_extra or {})
    try:
        result = subprocess.run(
            ["git", "-c", "core.hooksPath=/dev/null", "-c", "credential.helper=",
             "-c", "http.followRedirects=false", *args],
            cwd=repo, env=env, input=payload, capture_output=True, timeout=150,
            check=False,
        )
    except (OSError, subprocess.TimeoutExpired):
        raise Blocked(f"git {args[0]} unavailable or timed out") from None
    if result.returncode not in (0, *allow):
        raise Blocked(f"git {args[0]} failed ({result.returncode})")
    return result


def resolved(repo, value, kind="commit"):
    if not isinstance(value, str) or not SHA.fullmatch(value):
        raise Blocked("invalid object identity")
    if git(repo, "rev-parse", "--verify", f"{value}^{{{kind}}}").stdout.strip().decode() != value:
        raise Blocked("Git object identity changed")
    return value


def remote_ref(repo, url, ref=REF):
    output = git(repo, "ls-remote", "--exit-code", "--refs", url, ref, allow=(2,))
    if output.returncode == 2:
        return None
    fields = output.stdout.decode("ascii").split()
    if len(fields) != 2 or fields[1] != ref or not SHA.fullmatch(fields[0]):
        raise Blocked("remote ref response is missing or ambiguous")
    return fields[0]


def git_tips(repo):
    tips = remote_ref(repo, FORK), remote_ref(repo, UPSTREAM)
    if None in tips:
        raise Blocked("public fork or upstream did not advertise main")
    return tips


def fetch_tips(repo, tips):
    for url, label, expected in zip((FORK, UPSTREAM), ("fork", "upstream"), tips):
        ref = f"refs/romarr-repair/{label}"
        git(repo, "fetch", "--no-tags", "--no-recurse-submodules", url, f"+{REF}:{ref}")
        if git(repo, "rev-parse", ref).stdout.decode().strip() != expected:
            raise Blocked("source changed while fetching")
    if git_tips(repo) != tips:
        raise Blocked("source changed after fetching")


def tree_entry(repo, commit, path):
    result = git(repo, "ls-tree", "-z", commit, "--", path).stdout
    if not result:
        return None
    try:
        metadata, name = result.removesuffix(b"\0").split(b"\t", 1)
        mode, kind, blob = metadata.decode("ascii").split()
    except (UnicodeError, ValueError):
        raise Blocked("unexpected Git tree entry") from None
    if (name.decode("utf-8") != path or kind != "blob" or mode != "100644"
            or not SHA.fullmatch(blob)):
        raise Blocked("workflow entry is not a regular file at the expected path")
    return blob


def merge_tree(repo, first, second):
    result = git(repo, "merge-tree", "--write-tree", "-z", first, second, allow=(1,))
    header, separator, rest = result.stdout.partition(b"\0")
    if not separator or not SHA.fullmatch(header.decode("ascii")):
        raise Blocked("git merge-tree returned an unexpected result")
    staged = rest.split(b"\0\0", 1)[0].split(b"\0")
    return result.returncode == 0, header.decode("ascii"), staged


def approved_stages():
    return [f"100644 {blob} {index}\t{NAS_PATH}".encode("ascii")
            for index, blob in enumerate(STAGE_BLOBS, 1)]


def repair_commit(repo, fork, upstream):
    timestamp = git(repo, "show", "-s", "--format=%ct", fork).stdout.decode().strip()
    if not timestamp.isdecimal():
        raise Blocked("fork timestamp cannot be pinned")
    with tempfile.TemporaryDirectory(prefix="romarr-repair-index-") as directory:
        env = {"GIT_INDEX_FILE": str(Path(directory) / "index")}
        git(repo, "read-tree", fork, env_extra=env)
        payload = "".join(f"100644 {blob}\t{path}\0" for path, blob in AFTER.items()).encode("ascii")
        git(repo, "update-index", "-z", "--index-info", env_extra=env, payload=payload)
        tree = git(repo, "write-tree", env_extra=env).stdout.decode().strip()
    author = {
        "GIT_AUTHOR_NAME": "ROMarr Fork Repair", "GIT_COMMITTER_NAME": "ROMarr Fork Repair",
        "GIT_AUTHOR_EMAIL": "romarr-fork-repair@users.noreply.github.com",
        "GIT_COMMITTER_EMAIL": "romarr-fork-repair@users.noreply.github.com",
        "GIT_AUTHOR_DATE": f"@{timestamp} +0000", "GIT_COMMITTER_DATE": f"@{timestamp} +0000",
    }
    message = f"{MESSAGE}\n\nRule: {RULE}\nFork: {fork}\nUpstream: {upstream}\n"
    commit = git(repo, "commit-tree", tree, "-p", fork, env_extra=author,
                 payload=message.encode("ascii")).stdout.decode().strip()
    return resolved(repo, commit), resolved(repo, tree, "tree")


def plan(repo, fork, upstream, *, replay_historical_rule=False):
    fork, upstream = resolved(repo, fork), resolved(repo, upstream)
    evidence = {"fork_sha": fork, "upstream_sha": upstream, "write_performed": False}
    for first, second in ((upstream, fork), (fork, upstream)):
        if git(repo, "merge-base", "--is-ancestor", first, second, allow=(1,)).returncode == 0:
            return evidence | {"status": "no-conflict"}
    clean, _, stages = merge_tree(repo, fork, upstream)
    if clean:
        return evidence | {"status": "no-conflict"}
    if not replay_historical_rule or stages != approved_stages():
        return evidence | {"status": "unrecognized-conflict"}
    if git(repo, "merge-base", "--is-ancestor", APPROVED_UPSTREAM, upstream, allow=(1,)).returncode:
        return evidence | {"status": "unrecognized-conflict"}
    if (any(tree_entry(repo, fork, path) != blob for path, blob in BEFORE.items())
            or any(tree_entry(repo, upstream, path) is not None for path in BEFORE if path != NAS_PATH)):
        return evidence | {"status": "unrecognized-conflict"}
    if any(tree_entry(repo, APPROVED_REPAIR, path) != blob for path, blob in AFTER.items()):
        raise Blocked("published repair template identity changed or is unavailable")
    repair, tree = repair_commit(repo, fork, upstream)
    modified = git(repo, "diff-tree", "-r", "--no-commit-id", "--name-only", "-z",
                   fork, repair).stdout.decode().rstrip("\0").split("\0")
    if set(modified) != set(AFTER):
        raise Blocked("repair changed unexpected paths")
    clean, sync_tree, _ = merge_tree(repo, repair, upstream)
    if not clean:
        return evidence | {"status": "repair-still-conflicts"}
    expected = AFTER | {NAS_PATH: SYNC_NAS_BLOB}
    if any(tree_entry(repo, sync_tree, path) != blob for path, blob in expected.items()):
        raise Blocked("upstream merge changed fork smoke validation")
    return evidence | {
        "status": "repair-ready", "rule": RULE, "repair_sha": repair,
        "repair_tree_sha": tree, "sync_tree_sha": sync_tree,
        "branch": f"romarr-fork-repair/{fork}-{upstream}",
    }


def poll(cache):
    cache.mkdir(mode=0o700, parents=True, exist_ok=True)
    if not (cache / "HEAD").is_file():
        if any(cache.iterdir()):
            raise Blocked("repair cache is not an empty directory or a Git repository")
        git(cache, "init", "--bare")
    if git(cache, "rev-parse", "--is-bare-repository").stdout.strip() != b"true":
        raise Blocked("repair requires an isolated bare repository")
    tips = git_tips(cache)
    fetch_tips(cache, tips)
    return plan(cache, *tips)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--replay", type=Path, help="replay the retired NAS rule using existing local Git objects")
    mode.add_argument("--observe", type=Path, help="fetch public tips into a dedicated bare cache")
    parser.add_argument("--fork")
    parser.add_argument("--upstream")
    args = parser.parse_args()
    if args.replay and not (args.fork and args.upstream) or args.observe and (args.fork or args.upstream):
        parser.error("replay requires both immutable source commits")
    try:
        if args.replay:
            result = plan(args.replay, args.fork, args.upstream, replay_historical_rule=True)
        else:
            result = poll(args.observe)
    except (Blocked, OSError, UnicodeError) as exc:
        # Git input, network output and repository-controlled data are never logged.
        reason = str(exc) if isinstance(exc, Blocked) else "repair storage or object decoding unavailable"
        print(json.dumps({"status": "collection-failed", "reason": reason, "write_performed": False}), flush=True)
        return 2
    print(json.dumps(result, sort_keys=True), flush=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
