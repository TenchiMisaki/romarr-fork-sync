#!/usr/bin/env python3
"""Build a disposable ROMarr merge candidate; never push or modify a real checkout.

Runs only in an unprivileged GitHub-hosted runner. No credential, deployment,
production filesystem, or protected branch is needed.
"""
import argparse
import datetime as dt
import json
import os
from pathlib import Path
import re
import subprocess
import sys
import time

from source_integrity import SourceMismatch, select_readonly_candidate_sha

UPSTREAM_URL = "https://github.com/BlizzHacker/romarr.git"
FORK_URL = "https://github.com/TenchiMisaki/romarr.git"
SHA = re.compile(r"^[0-9a-f]{40}$")
START = time.monotonic()


class CandidateBlocked(RuntimeError):
    """Unexpected source identity, conflict, or unsafe local state."""


def run(*args, cwd=None, timeout=180, allow_failure=False):
    env = os.environ.copy()
    # cwd does not override Git's inherited index/object-store/repository paths.
    # Only disposable-workspace Git invocations are permitted here.
    for key in (
        "GIT_DIR", "GIT_WORK_TREE", "GIT_INDEX_FILE", "GIT_COMMON_DIR",
        "GIT_OBJECT_DIRECTORY", "GIT_ALTERNATE_OBJECT_DIRECTORIES",
        "GIT_NAMESPACE", "GIT_CEILING_DIRECTORIES",
        "GIT_GRAFT_FILE", "GIT_SHALLOW_FILE",
    ):
        env.pop(key, None)
    env["GIT_TERMINAL_PROMPT"] = "0"
    env["GIT_CONFIG_NOSYSTEM"] = "1"
    env["GIT_NO_REPLACE_OBJECTS"] = "1"
    # Keep the controller's read-only API credential out of all git commands.
    env.pop("ROMARR_READ_TOKEN", None)
    result = subprocess.run(
        list(args), cwd=cwd, env=env, text=True,
        stdout=subprocess.PIPE, stderr=subprocess.PIPE,
        timeout=timeout, check=False,
    )
    if result.returncode and not allow_failure:
        # Do not print remote command stderr; it may contain sensitive data.
        raise CandidateBlocked(f"Read-only candidate command failed: {args[0]} ({result.returncode})")
    return result


def git(workspace, *args, timeout=180, allow_failure=False):
    return run("git", *args, cwd=workspace, timeout=timeout, allow_failure=allow_failure)


def ref(workspace, name):
    value = git(workspace, "rev-parse", "--verify", name).stdout.strip()
    if not SHA.fullmatch(value):
        raise CandidateBlocked("Invalid pinned Git ref")
    return value


def read_exact_remote_main(workspace, remote):
    """Read exactly refs/heads/main, never a similarly suffixed backup branch."""
    if remote not in ("fork", "upstream"):
        raise CandidateBlocked("Unexpected source remote identity")
    result = git(
        workspace, "ls-remote", "--exit-code", "--heads",
        remote, "refs/heads/main",
    )
    lines = result.stdout.splitlines()
    if len(lines) != 1:
        raise CandidateBlocked("Remote exact main ref count is not one")
    parts = lines[0].split("\t")
    if (len(parts) != 2 or not SHA.fullmatch(parts[0])
            or parts[1] != "refs/heads/main"):
        raise CandidateBlocked("Remote exact main ref identity invalid")
    return parts[0]


def require_supported_staging_disposition(disposition):
    """Block fast-forward states before testing a stale fork-only tree."""
    if disposition == "fast-forward-only":
        raise CandidateBlocked(
            "Fast-forward-only source state is unsupported by merge-candidate "
            "validation; no candidate was tested"
        )


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--workspace", required=True, type=Path)
    parser.add_argument("--manifest", required=True, type=Path)
    args = parser.parse_args()
    workspace = args.workspace.resolve()
    manifest = args.manifest.resolve()
    print("================ PREFLIGHT CHECK ================", flush=True)
    print("Script: scripts/validate_candidate.py", flush=True)
    print(f"Local start: {dt.datetime.now().astimezone().isoformat(timespec='seconds')}", flush=True)
    print(f"Expected runner: GitHub Actions isolated Ubuntu job", flush=True)
    print(f"Detected runner: {os.getenv('RUNNER_OS', '<unset>')} / {os.getenv('GITHUB_REPOSITORY', '<unset>')}", flush=True)
    print("Upstream: BlizzHacker/romarr:main; fork: TenchiMisaki/romarr:main", flush=True)
    print(f"Target workspace: {workspace}", flush=True)
    if os.getenv("GITHUB_REPOSITORY") != "TenchiMisaki/romarr-fork-sync" or os.getenv("RUNNER_OS") != "Linux":
        raise CandidateBlocked("Wrong controller/runner context")
    if workspace.exists():
        raise CandidateBlocked("Workspace already exists; refuse overwrite")
    if manifest.exists():
        raise CandidateBlocked("Manifest already exists; refuse overwrite")
    if not workspace.parent.is_dir() or not manifest.parent.is_dir():
        raise CandidateBlocked("Parent directory missing")
    run("git", "clone", "--quiet", "--no-tags", "--single-branch", "--branch", "main",
        "--origin", "fork", FORK_URL, str(workspace), timeout=240)
    if git(workspace, "remote", "get-url", "fork").stdout.strip() != FORK_URL:
        raise CandidateBlocked("Fork origin identity mismatch")
    git(workspace, "remote", "add", "upstream", UPSTREAM_URL)
    if git(workspace, "remote", "get-url", "upstream").stdout.strip() != UPSTREAM_URL:
        raise CandidateBlocked("Upstream remote identity mismatch")
    # Ask the remote for its exact tip first. GitHub's advertised main during
    # a fetch can lag a fresh ls-remote observation; fetch by observed object ID.
    # Two consecutive observations are required, with three bounded attempts.
    for attempt in range(1, 4):
        fork_want = read_exact_remote_main(workspace, "fork")
        upstream_want = read_exact_remote_main(workspace, "upstream")
        # These fetch operations are read-only; a changed tip requires an
        # entirely new candidate, never an update of a previously tested one.
        git(workspace, "fetch", "--quiet", "--no-tags", "fork", fork_want, timeout=240)
        fork = ref(workspace, "FETCH_HEAD")
        git(workspace, "fetch", "--quiet", "--no-tags", "upstream", upstream_want, timeout=240)
        upstream = ref(workspace, "FETCH_HEAD")
        if fork != fork_want or upstream != upstream_want:
            raise CandidateBlocked("Exact-object fetch did not match requested SHA")
        stable = True
        for stability_pass in range(1, 3):
            fork_live = read_exact_remote_main(workspace, "fork")
            upstream_live = read_exact_remote_main(workspace, "upstream")
            if fork_live != fork or upstream_live != upstream:
                stable = False
                print(
                    f"Transient branch movement: attempt {attempt}/3, "
                    f"stability pass {stability_pass}/2; "
                    f"fork fetched={fork} observed={fork_live}; "
                    f"upstream fetched={upstream} observed={upstream_live}; "
                    f"elapsed={time.monotonic() - START:.1f}s",
                    flush=True,
                )
                break
            if stability_pass == 1:
                time.sleep(2)
        if stable:
            print(f"PASS: remote tips stable for 2/2 passes on attempt {attempt}/3", flush=True)
            break
        if attempt == 3:
            raise CandidateBlocked("Branch moved during all 3 bounded attempts")
        print(f"Retrying transient source movement in 3s (attempt {attempt}/3)", flush=True)
        time.sleep(3)
    upstream_transport_disagreement = False
    # Compare independent REST refs before attempting any merge or history
    # interpretation. If providers disagree, do not call it a source conflict.
    import urllib.request
    for repository, observed in (
        ("BlizzHacker/romarr", upstream),
        ("TenchiMisaki/romarr", fork),
    ):
        read_token = os.getenv("ROMARR_READ_TOKEN", "")
        if not read_token:
            raise CandidateBlocked("Read-only GitHub API token missing; no merge")
        request = urllib.request.Request(
            f"https://api.github.com/repos/{repository}/git/ref/heads/main",
            headers={"Accept": "application/vnd.github+json",
                     "Authorization": "Bearer " + read_token,
                     "User-Agent": "romarr-sync-v2-staging",
                     "X-GitHub-Api-Version": "2022-11-28",
                     "Cache-Control": "no-cache"},
        )
        try:
            with urllib.request.urlopen(request, timeout=20) as response:
                rest_ref = json.loads(response.read().decode("utf-8"))
        except Exception as exc:
            raise CandidateBlocked(
                f"Independent REST ref unavailable for {repository}: {type(exc).__name__}"
            ) from None
        rest_name = rest_ref.get("ref")
        api_sha = (rest_ref.get("object") or {}).get("sha")
        try:
            exact_sha, mismatched = select_readonly_candidate_sha(
                repository, observed, rest_name, api_sha
            )
        except SourceMismatch as exc:
            raise CandidateBlocked(str(exc) + "; no merge or promotion") from None
        if mismatched:
            # Read-only diagnostics may test the exact REST-pinned commit.
            # The staging manifest explicitly FORBIDS automatic promotion.
            print(
                f"WARNING: {repository} Git tip={observed}; "
                f"REST tip={api_sha}. Attempting exact REST-SHA candidate only.",
                flush=True,
            )
            outcome = git(
                workspace, "fetch", "--quiet", "--no-tags", "upstream",
                exact_sha, timeout=240, allow_failure=True
            )
            if outcome.returncode:
                raise CandidateBlocked(
                    "Cannot fetch exact REST-pinned upstream SHA from Git transport"
                )
            if ref(workspace, "FETCH_HEAD") != exact_sha:
                raise CandidateBlocked("Fetched candidate SHA differs from REST-pinned SHA")
            upstream = exact_sha
            upstream_transport_disagreement = True

    # The fork's most recently accepted upstream merge incorporated this
    # baseline. A routine upstream advance must still contain that commit.
    trusted_upstream = "3de9552dce4c18d895a97f7e20b6e2d0a7b0641d"
    if git(workspace, "merge-base", "--is-ancestor", trusted_upstream, fork, allow_failure=True).returncode:
        raise CandidateBlocked("Fork no longer contains trusted upstream baseline")
    if git(workspace, "merge-base", "--is-ancestor", trusted_upstream, upstream, allow_failure=True).returncode:
        raise CandidateBlocked("Upstream tip does not descend from trusted baseline; possible history rewrite")

    base = git(workspace, "merge-base", fork, upstream).stdout.strip()
    if not SHA.fullmatch(base):
        raise CandidateBlocked("Merge-base invalid")
    if fork == upstream:
        disposition = "identical"
    elif base == upstream:
        disposition = "ahead-noop"
    elif base == fork:
        disposition = "fast-forward-only"
    else:
        disposition = "merge-candidate"
    require_supported_staging_disposition(disposition)
    git(workspace, "checkout", "--detach", "--quiet", fork)
    candidate = fork
    if disposition == "merge-candidate":
        # All repository content is untrusted. No credentials enter this job.
        outcome = git(
            workspace, "-c", "user.name=ROMarr Sync Validation",
            "-c", "user.email=sync-validation@users.noreply.github.com",
            "-c", "core.hooksPath=/dev/null",
            "merge", "--no-ff", "--no-edit", upstream, timeout=240, allow_failure=True,
        )
        if outcome.returncode:
            conflicts = git(workspace, "diff", "--name-only", "--diff-filter=U", allow_failure=True)
            conflicted_paths = [line for line in conflicts.stdout.splitlines() if line][:30]
            if conflicted_paths:
                print("Unmerged source paths: " + ", ".join(conflicted_paths), flush=True)
                raise CandidateBlocked("Actual merge conflict; preserving both source refs")
            # Git itself can report unrelated setup/identity errors; do not
            # mislabel them as a source-level merge conflict.
            diagnostic = outcome.stderr.strip().splitlines()
            if diagnostic:
                print("Git merge diagnostic: " + diagnostic[-1][:240], flush=True)
            raise CandidateBlocked(f"Git merge command failed (exit {outcome.returncode}); no conflicts detected")
        candidate = ref(workspace, "HEAD")
        parents = git(workspace, "rev-list", "--parents", "-n", "1", "HEAD").stdout.strip().split()
        if parents != [candidate, fork, upstream]:
            raise CandidateBlocked("Candidate does not contain exact two expected parents")
        if git(workspace, "status", "--porcelain").stdout.strip():
            raise CandidateBlocked("Candidate checkout not clean after merge")
    info = {
        "disposition": disposition, "upstream_sha": upstream, "fork_sha": fork,
        "merge_base_sha": base, "candidate_sha": candidate,
        "candidate_tree_sha": ref(workspace, "HEAD^{tree}"),
        "remote_write": False, "promotion_authorized": False,
        "upstream_git_rest_disagreement": upstream_transport_disagreement,
        "privacy_review": "NOT TESTED", "scanner": "NOT TESTED",
        "combined_native": "NOT TESTED", "docker_images": "NOT TESTED",
        "windows_native": "NOT TESTED",
    }
    manifest.write_text(json.dumps(info, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    print(f"Disposition: {disposition}", flush=True)
    print(f"Upstream: {upstream}; fork: {fork}; merge base: {base}", flush=True)
    print(f"Candidate: {candidate}; tree: {info['candidate_tree_sha']}", flush=True)
    print("PASS: isolated Git candidate prepared; no remote writes", flush=True)


if __name__ == "__main__":
    try:
        main()
    except (CandidateBlocked, subprocess.TimeoutExpired, OSError) as error:
        message = str(error) if isinstance(error, CandidateBlocked) else type(error).__name__
        print(f"BLOCKED: {message}", flush=True)
        sys.exit(2)
    finally:
        print("================ DIAGNOSTIC FINISH ================", flush=True)
        print(f"Local finish: {dt.datetime.now().astimezone().isoformat(timespec='seconds')}", flush=True)
        print(f"Elapsed: {time.monotonic() - START:.1f}s", flush=True)
