"""Prepare and verify a two-parent candidate in a disposable local clone.

This module has no network, credential, ref-update, or publication path. The
caller supplies immutable source commit IDs obtained by an independently
verified read-only source collector.
"""
from __future__ import annotations

import os
from pathlib import Path
import re
import subprocess

SHA = re.compile(r"^[0-9a-f]{40}$")


class ReconciliationBlocked(RuntimeError):
    """Missing, stale, conflicting, or unverifiable source state."""


class MergeConflict(ReconciliationBlocked):
    """The exact source commits cannot be merged cleanly."""


def _run(repo: Path, *args: str, allow_failure: bool = False) -> subprocess.CompletedProcess[str]:
    env = os.environ.copy()
    for key in tuple(env):
        if key.startswith("GIT_") or key in {
            "ROMARR_READ_TOKEN", "ROMARR_FORK_TOKEN", "GH_TOKEN",
            "GITHUB_TOKEN", "ACTIONS_RUNTIME_TOKEN",
        }:
            env.pop(key, None)
    env.update({
        "GIT_TERMINAL_PROMPT": "0",
        "GIT_CONFIG_NOSYSTEM": "1",
        "GIT_CONFIG_GLOBAL": os.devnull,
        "GIT_NO_REPLACE_OBJECTS": "1",
    })
    try:
        result = subprocess.run(
            ["git", *args], cwd=repo, env=env, text=True,
            stdout=subprocess.PIPE, stderr=subprocess.PIPE, timeout=180, check=False,
        )
    except (OSError, subprocess.TimeoutExpired) as exc:
        raise ReconciliationBlocked(f"Git {args[0]} unavailable or timed out") from exc
    if result.returncode and not allow_failure:
        raise ReconciliationBlocked(f"Git {args[0]} failed ({result.returncode})")
    return result


def _commit(repo: Path, value: str, label: str) -> str:
    if not isinstance(value, str) or not SHA.fullmatch(value):
        raise ReconciliationBlocked(f"invalid {label} commit SHA")
    resolved = _run(repo, "rev-parse", "--verify", f"{value}^{{commit}}").stdout.strip()
    if resolved != value:
        raise ReconciliationBlocked(f"{label} commit is unavailable or mismatched")
    return value


def _ancestor(repo: Path, older: str, newer: str) -> bool:
    result = _run(repo, "merge-base", "--is-ancestor", older, newer, allow_failure=True)
    if result.returncode not in (0, 1):
        raise ReconciliationBlocked("Git could not verify source ancestry")
    return result.returncode == 0


def classify(repo: Path, fork_sha: str, upstream_sha: str) -> tuple[str, str | None]:
    """Classify exact local Git ancestry; remote/API comparison is separate."""
    fork_sha = _commit(repo, fork_sha, "fork")
    upstream_sha = _commit(repo, upstream_sha, "upstream")
    if fork_sha == upstream_sha:
        return "identical", fork_sha
    common = _run(repo, "merge-base", fork_sha, upstream_sha, allow_failure=True)
    base = common.stdout.strip()
    if common.returncode or not SHA.fullmatch(base):
        raise ReconciliationBlocked("common ancestor is missing or invalid")
    fork_ancestor = _ancestor(repo, fork_sha, upstream_sha)
    upstream_ancestor = _ancestor(repo, upstream_sha, fork_sha)
    if fork_ancestor and not upstream_ancestor:
        return "fast-forward-only", base
    if upstream_ancestor and not fork_ancestor:
        return "ahead-noop", base
    if not fork_ancestor and not upstream_ancestor and base not in (fork_sha, upstream_sha):
        return "merge-candidate", base
    raise ReconciliationBlocked("Git ancestry is inconsistent; no candidate prepared")


def require_stable_tips(expected_fork: str, expected_upstream: str,
                        live_fork: str, live_upstream: str) -> None:
    """Reject candidate evidence if either independently read ref has moved."""
    values = (expected_fork, expected_upstream, live_fork, live_upstream)
    if any(not isinstance(value, str) or not SHA.fullmatch(value) for value in values):
        raise ReconciliationBlocked("missing or malformed live source tip")
    if (live_fork, live_upstream) != (expected_fork, expected_upstream):
        raise ReconciliationBlocked("source refs moved; discard this candidate and recollect")


def prepare(repo: Path, fork_sha: str, upstream_sha: str) -> dict[str, str]:
    """Merge exact divergent tips and verify immutable commit/tree/parent IDs."""
    repo = repo.resolve()
    state, base = classify(repo, fork_sha, upstream_sha)
    if state != "merge-candidate" or base is None:
        raise ReconciliationBlocked(f"state {state} does not require a two-parent merge")
    if _run(repo, "status", "--porcelain").stdout.strip():
        raise ReconciliationBlocked("candidate repository is not clean")

    # The source checkout is already an isolated disposable clone. Detaching at
    # the exact fork parent makes parent 1 explicit and keeps the candidate
    # branch from touching either remote-tracking ref.
    _run(repo, "checkout", "--detach", "--quiet", fork_sha)
    outcome = _run(
        repo, "-c", "user.name=ROMarr Reconciliation Candidate",
        "-c", "user.email=reconciliation@users.noreply.github.com",
        "-c", "core.hooksPath=/dev/null", "merge", "--no-ff", "--no-edit",
        upstream_sha, allow_failure=True,
    )
    if outcome.returncode:
        conflict = _run(repo, "diff", "--name-only", "--diff-filter=U", allow_failure=True)
        paths = [line for line in conflict.stdout.splitlines() if line]
        if paths:
            raise MergeConflict("merge conflicts: " + ", ".join(paths[:30]))
        raise ReconciliationBlocked(f"merge failed without a conflict ({outcome.returncode})")

    candidate = _run(repo, "rev-parse", "--verify", "HEAD").stdout.strip()
    tree = _run(repo, "rev-parse", "--verify", "HEAD^{tree}").stdout.strip()
    parents = _run(repo, "rev-list", "--parents", "-n", "1", candidate).stdout.strip().split()
    if parents != [candidate, fork_sha, upstream_sha]:
        raise ReconciliationBlocked("candidate ordered parents differ from exact source tips")
    if not SHA.fullmatch(candidate) or not SHA.fullmatch(tree):
        raise ReconciliationBlocked("candidate commit or tree identity is malformed")
    if not (_ancestor(repo, fork_sha, candidate) and _ancestor(repo, upstream_sha, candidate)):
        raise ReconciliationBlocked("candidate does not retain both source histories")
    if _run(repo, "status", "--porcelain").stdout.strip():
        raise ReconciliationBlocked("candidate checkout is not clean after merge")
    return {
        "disposition": "merge-candidate",
        "fork_sha": fork_sha,
        "upstream_sha": upstream_sha,
        "merge_base_sha": base,
        "candidate_sha": candidate,
        "candidate_tree_sha": tree,
        "remote_write": "false",
        "promotion_authorized": "false",
    }
