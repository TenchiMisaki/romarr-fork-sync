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
import urllib.request

from source_integrity import SourceMismatch, verify_git_rest_ref
from reconciliation_candidate import (
    MergeConflict, ReconciliationBlocked,
    classify as classify_git_history,
    prepare as prepare_reconciliation_candidate,
    require_stable_tips,
)

UPSTREAM_URL = "https://github.com/BlizzHacker/romarr.git"
FORK_URL = "https://github.com/TenchiMisaki/romarr.git"
SHA = re.compile(r"^[0-9a-f]{40}$")
START = time.monotonic()


class CandidateBlocked(RuntimeError):
    """Unexpected source identity, conflict, or unsafe local state."""


class RejectRedirect(urllib.request.HTTPRedirectHandler):
    """Do not forward the read token to a redirected host or endpoint."""

    def redirect_request(self, req, fp, code, msg, headers, newurl):
        raise CandidateBlocked("GitHub API redirect refused")


def read_github_rest_main(repository, token):
    if repository not in ("BlizzHacker/romarr", "TenchiMisaki/romarr"):
        raise CandidateBlocked("Unexpected GitHub source repository")
    url = f"https://api.github.com/repos/{repository}/git/ref/heads/main"
    request = urllib.request.Request(
        url,
        headers={
            "Accept": "application/vnd.github+json",
            "Authorization": "Bearer " + token,
            "User-Agent": "romarr-sync-reconciliation-candidate",
            "X-GitHub-Api-Version": "2022-11-28",
            "Cache-Control": "no-cache",
        },
    )
    try:
        opener = urllib.request.build_opener(RejectRedirect())
        with opener.open(request, timeout=20) as response:
            if response.geturl() != url or response.status != 200:
                raise CandidateBlocked("GitHub REST response identity mismatch")
            data = json.loads(response.read().decode("utf-8"))
    except CandidateBlocked:
        raise
    except Exception as exc:
        raise CandidateBlocked(
            f"Independent REST ref unavailable for {repository}: {type(exc).__name__}"
        ) from None
    ref_name = data.get("ref")
    value = (data.get("object") or {}).get("sha")
    if ref_name != "refs/heads/main" or not isinstance(value, str) or not SHA.fullmatch(value):
        raise CandidateBlocked(f"Malformed exact REST main ref for {repository}")
    return ref_name, value


def run(*args, cwd=None, timeout=180, allow_failure=False):
    env = os.environ.copy()
    # cwd does not override Git's inherited index/object-store/repository paths.
    # Only disposable-workspace Git invocations are permitted here.
    for key in tuple(env):
        if key.startswith("GIT_") or key in {
            "ROMARR_READ_TOKEN", "ROMARR_FORK_TOKEN", "GH_TOKEN",
            "GITHUB_TOKEN", "ACTIONS_RUNTIME_TOKEN",
        }:
            env.pop(key, None)
    env["GIT_TERMINAL_PROMPT"] = "0"
    env["GIT_CONFIG_NOSYSTEM"] = "1"
    env["GIT_CONFIG_GLOBAL"] = os.devnull
    env["GIT_NO_REPLACE_OBJECTS"] = "1"
    try:
        result = subprocess.run(
            list(args), cwd=cwd, env=env, text=True,
            stdout=subprocess.PIPE, stderr=subprocess.PIPE,
            timeout=timeout, check=False,
        )
    except subprocess.TimeoutExpired:
        raise CandidateBlocked(
            f"Read-only candidate command timed out: {args[0]} after {timeout}s"
        ) from None
    except OSError as exc:
        raise CandidateBlocked(
            f"Read-only candidate command could not start: {args[0]} ({type(exc).__name__})"
        ) from None
    if result.returncode and not allow_failure:
        # Never print Git stderr: remote and filesystem diagnostics may contain secrets.
        reason = safe_git_failure_reason(result.stderr)
        suffix = f"; {reason}" if reason else "; no safe diagnostic category recognized"
        raise CandidateBlocked(
            f"Read-only candidate command failed: {args[0]} ({result.returncode}){suffix}"
        )
    return result


def safe_git_failure_reason(stderr):
    """Map Git stderr to fixed, non-sensitive diagnostic categories."""
    message = str(stderr or "").casefold()
    categories = (
        (("could not resolve host", "temporary failure in name resolution",
          "name or service not known"), "remote DNS lookup failed"),
        (("failed to connect", "connection timed out", "connection refused"),
         "remote connection failed"),
        (("ssl certificate problem", "certificate verify failed",
          "tls handshake"), "TLS certificate validation failed"),
        (("couldn't find remote ref", "could not find remote ref"),
         "requested remote ref is unavailable"),
        (("not our ref", "unadvertised object"),
         "requested remote object is unavailable"),
        (("bad object", "not a valid object name", "not a commit object"),
         "requested Git object is unavailable or malformed"),
        (("could not lock", "index.lock", "unable to create"),
         "Git repository lock could not be acquired"),
        (("permission denied", "access denied"),
         "read-only workspace access was denied"),
        (("automatic merge failed", "conflict (content)", "unmerged files"),
         "merge conflict requires reviewed resolution"),
    )
    for markers, category in categories:
        if any(marker in message for marker in markers):
            return category
    return ""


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
    # Compare independent REST refs before attempting any merge or history
    # interpretation. A mismatch makes the candidate stale/ambiguous; block.
    read_token = os.getenv("ROMARR_READ_TOKEN", "")
    if not read_token:
        raise CandidateBlocked("Read-only GitHub API token missing; no merge")
    for repository, observed in (
        ("BlizzHacker/romarr", upstream),
        ("TenchiMisaki/romarr", fork),
    ):
        rest_name, api_sha = read_github_rest_main(repository, read_token)
        try:
            verify_git_rest_ref(repository, observed, rest_name, api_sha)
        except SourceMismatch as exc:
            raise CandidateBlocked(str(exc) + "; no merge or promotion") from None

    # The fork's most recently accepted upstream merge incorporated this
    # baseline. A routine upstream advance must still contain that commit.
    trusted_upstream = "3de9552dce4c18d895a97f7e20b6e2d0a7b0641d"
    if git(workspace, "merge-base", "--is-ancestor", trusted_upstream, fork, allow_failure=True).returncode:
        raise CandidateBlocked("Fork no longer contains trusted upstream baseline")
    if git(workspace, "merge-base", "--is-ancestor", trusted_upstream, upstream, allow_failure=True).returncode:
        raise CandidateBlocked("Upstream tip does not descend from trusted baseline; possible history rewrite")

    try:
        disposition, base = classify_git_history(workspace, fork, upstream)
    except ReconciliationBlocked as exc:
        raise CandidateBlocked(str(exc)) from None
    if base is None:
        raise CandidateBlocked("Git ancestry has no common base")
    require_supported_staging_disposition(disposition)
    candidate = fork
    resolution_id = "not-required"
    if disposition == "merge-candidate":
        # All repository content is untrusted. No credential enters this job.
        try:
            prepared = prepare_reconciliation_candidate(workspace, fork, upstream)
        except MergeConflict as exc:
            raise CandidateBlocked(str(exc) + "; preserving both source refs") from None
        except ReconciliationBlocked as exc:
            raise CandidateBlocked(str(exc)) from None
        candidate = prepared["candidate_sha"]
        base = prepared["merge_base_sha"]
        resolution_id = prepared["resolution_id"]
    info = {
        "disposition": disposition, "upstream_sha": upstream, "fork_sha": fork,
        "merge_base_sha": base, "candidate_sha": candidate,
        "candidate_tree_sha": ref(workspace, "HEAD^{tree}"),
        "resolution_id": resolution_id,
        "remote_write": False, "promotion_authorized": False,
        "upstream_git_rest_disagreement": False,
        "privacy_review": "NOT TESTED", "scanner": "NOT TESTED",
        "combined_native": "NOT TESTED", "docker_images": "NOT TESTED",
        "windows_native": "NOT TESTED",
    }
    try:
        require_stable_tips(
            fork, upstream,
            read_exact_remote_main(workspace, "fork"),
            read_exact_remote_main(workspace, "upstream"),
        )
    except ReconciliationBlocked as exc:
        raise CandidateBlocked(str(exc)) from None
    for repository, expected in (
        ("BlizzHacker/romarr", upstream),
        ("TenchiMisaki/romarr", fork),
    ):
        _, live_api_sha = read_github_rest_main(repository, read_token)
        if live_api_sha != expected:
            raise CandidateBlocked(f"{repository} API ref moved during candidate preparation")
    info["source_rechecked_at"] = dt.datetime.now(dt.timezone.utc).isoformat(timespec="seconds")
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
