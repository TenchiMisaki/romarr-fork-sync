"""Stage one scanned candidate and wait for a bound Windows result."""

import fcntl
import json
import os
from pathlib import Path
import shlex
import stat
import subprocess
import tempfile
import urllib.request

from scripts.vm_public_api import authenticate_public_read
from scripts.windows_candidate_receipt import SHA, WindowsCandidateBlocked, verify_windows_candidate

API = "https://api.github.com/repos/TenchiMisaki/romarr"
DESTINATION = "ssh://git@ssh.github.com:443/TenchiMisaki/romarr.git"
PUBLIC_GIT = "https://github.com/TenchiMisaki/romarr.git"
WORKFLOW_BASE = "8c00f36ea22ba5e2479954f5bd410fb9600a4f55"
WORKFLOWS_TREE = "c86e1fda6f8e1341e5c823a45ecb42d69f4287f6"
ATTEMPT = 1
HOOK = """#!/bin/sh
set -eu
[ "$#" = 2 ] && [ "$1" = "$STAGE_DEST" ] && [ "$2" = "$STAGE_DEST" ] || exit 1
IFS=' ' read -r local_ref candidate remote_ref old
[ "$local_ref" = "$STAGE_SHA" ] && [ "$candidate" = "$STAGE_SHA" ] || exit 1
[ "$remote_ref" = "$STAGE_REF" ] && [ "$old" = 0000000000000000000000000000000000000000 ] || exit 1
if IFS= read -r extra; then exit 1; fi
"""


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


def _github(path):
    headers = {"Accept": "application/vnd.github+json",
               "X-GitHub-Api-Version": "2026-03-10", "Cache-Control": "no-cache"}
    request = urllib.request.Request(API + path, headers=headers)
    try:
        with urllib.request.build_opener(_NoRedirect).open(authenticate_public_read(request), timeout=25) as response:
            data = response.read(2_000_001)
            if len(data) > 2_000_000:
                raise WindowsCandidateBlocked("Windows API response exceeded size limit")
            return json.loads(data)
    except (OSError, ValueError):
        raise WindowsCandidateBlocked("Windows GitHub request failed or could not be confirmed") from None


def _git(repo, home, *args, extra=None):
    env = {"PATH": os.defpath, "HOME": str(home), "XDG_CONFIG_HOME": str(home),
           "GIT_CONFIG_NOSYSTEM": "1", "GIT_CONFIG_GLOBAL": os.devnull,
           "GIT_TERMINAL_PROMPT": "0", "GIT_LFS_SKIP_PUSH": "1"}
    env.update(extra or {})
    try:
        result = subprocess.run(["git", *args], cwd=repo, env=env, capture_output=True,
                                text=True, check=True, timeout=90)
    except (OSError, subprocess.SubprocessError):
        raise WindowsCandidateBlocked("Candidate staging Git operation could not be confirmed") from None
    return result.stdout.strip()


def _stage(repo, work, candidate, fork, ssh, *, prefix="romarr-windows-candidate", label="Windows"):
    # Publish candidate reachability through a carrier whose tree is already on
    # fork main. A push never loads workflow files from the unreviewed tree.
    ref = f"refs/tags/{prefix}/{candidate}"
    base_tree = _git(repo, work, "rev-parse", f"{fork}^{{tree}}")
    identity = {"GIT_AUTHOR_NAME": "ROMarr Windows Candidate",
                "GIT_AUTHOR_EMAIL": "reconciliation@users.noreply.github.com",
                "GIT_COMMITTER_NAME": "ROMarr Windows Candidate",
                "GIT_COMMITTER_EMAIL": "reconciliation@users.noreply.github.com",
                "GIT_AUTHOR_DATE": "2000-01-01T00:00:00Z",
                "GIT_COMMITTER_DATE": "2000-01-01T00:00:00Z"}
    carrier = _git(repo, work, "commit-tree", base_tree, "-p", fork, "-p", candidate,
                   "-m", f"Stage published-source candidate {candidate} for {label} validation",
                   extra=identity)
    if not SHA.fullmatch(carrier):
        raise WindowsCandidateBlocked("Windows candidate carrier could not be verified")
    wanted = f"{carrier}\t{ref}"
    seen = _git(repo, work, "-c", "credential.helper=", "ls-remote", "--refs", PUBLIC_GIT, ref)
    if seen == wanted:
        return carrier
    if seen:
        raise WindowsCandidateBlocked("Candidate staging ref already points elsewhere")
    hooks = work / f"{prefix}-stage-hooks"
    hooks.mkdir(mode=0o700)
    hook = hooks / "pre-push"
    hook.write_text(HOOK, encoding="ascii")
    hook.chmod(0o700)
    _git(repo, work, "-c", f"core.hooksPath={hooks}", "-c", "credential.helper=",
         "push", "--porcelain", "--no-follow-tags", "--recurse-submodules=no",
         DESTINATION, f"{carrier}:{ref}",
         extra={"GIT_SSH_COMMAND": shlex.join(ssh), "STAGE_DEST": DESTINATION,
                "STAGE_SHA": carrier, "STAGE_REF": ref})
    if _git(repo, work, "-c", "credential.helper=", "ls-remote", "--refs", PUBLIC_GIT, ref) != wanted:
        raise WindowsCandidateBlocked("Candidate staging ref failed public readback")
    return carrier


def _private_open(path, flags):
    fd = os.open(path, flags | os.O_NOFOLLOW | os.O_NONBLOCK, 0o600)
    info = os.fstat(fd)
    if info.st_uid != os.geteuid() or not stat.S_ISREG(info.st_mode) or info.st_mode & 0o077:
        os.close(fd)
        raise WindowsCandidateBlocked("Windows gate requires owner-only record files")
    return fd


def _save_record(path, record):
    with tempfile.NamedTemporaryFile(mode="w", encoding="ascii", dir=path.parent,
                                     prefix=".windows-", delete=False) as stream:
        temporary = Path(stream.name)
        try:
            json.dump(record, stream, sort_keys=True)
            stream.flush()
            os.fsync(stream.fileno())
            os.replace(temporary, path)
        finally:
            temporary.unlink(missing_ok=True)
    folder = os.open(path.parent, os.O_RDONLY | os.O_DIRECTORY)
    try:
        os.fsync(folder)
    finally:
        os.close(folder)


def verify_or_start_windows(work, repo, receipt, state, ssh, *, request=_github, stage=_stage):
    return verify_or_start_candidate(work, repo, receipt, state, ssh,
        workflow_base=WORKFLOW_BASE, workflows_tree=WORKFLOWS_TREE,
        workflow="windows.yml", prefix="romarr-windows-candidate", label="Windows",
        verify=verify_windows_candidate, request=request, stage=stage)


def verify_or_start_candidate(work, repo, receipt, state, ssh, *, workflow_base, workflows_tree,
                              workflow, prefix, label, verify, request=_github, stage=_stage):
    """Stage a candidate once, then verify the Windows run for its carrier."""
    candidate, fork = receipt["candidate_sha"], receipt["fork_sha"]
    if not SHA.fullmatch(candidate) or not SHA.fullmatch(fork):
        raise WindowsCandidateBlocked("Invalid Windows staging commit identity")
    _git(repo, work, "merge-base", "--is-ancestor", workflow_base, fork)
    if _git(repo, work, "rev-parse", f"{workflow_base}:.github/workflows") != workflows_tree:
        raise WindowsCandidateBlocked("Pinned public staging workflow tree failed verification")
    lock = state / f"{label.lower()}-tag-{candidate}.lock"
    path = state / f"{label.lower()}-tag-{candidate}.json"
    with os.fdopen(_private_open(lock, os.O_WRONLY | os.O_CREAT), "w") as lock_file:
        try:
            fcntl.flock(lock_file, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            return None
        expected = {"candidate_sha": candidate, "workflow_sha": workflow_base, "run_attempt": ATTEMPT}
        context = {**expected, "fork_sha": fork, "upstream_sha": receipt["upstream_sha"]}
        if not path.exists():
            # An intent survives a crash or ambiguous response. Never repeat a write.
            _save_record(path, context)
            carrier = stage(repo, work, candidate, workflow_base, ssh, prefix=prefix, label=label)
            if not isinstance(carrier, str) or not SHA.fullmatch(carrier):
                raise WindowsCandidateBlocked("Candidate carrier was not confirmed")
            _save_record(path, {**context, "carrier_sha": carrier})
            return None
        with os.fdopen(_private_open(path, os.O_RDONLY), "r", encoding="ascii") as stream:
            record = json.loads(stream.read(4097))
        carrier = record.get("carrier_sha") if isinstance(record, dict) else None
        if (not isinstance(carrier, str) or not SHA.fullmatch(carrier)
                or record != {**context, "carrier_sha": carrier}):
            raise WindowsCandidateBlocked("Candidate staging is unconfirmed or stale; reconcile before retry")
        ref = f"refs/tags/{prefix}/{candidate}"
        observed = _git(repo, work, "-c", "credential.helper=", "ls-remote", "--refs", PUBLIC_GIT, ref)
        if observed != f"{carrier}\t{ref}":
            raise WindowsCandidateBlocked("Candidate validation tag is missing or changed")
        response = request(f"/actions/workflows/{workflow}/runs?event=push&head_sha={carrier}&per_page=100")
        runs = response.get("workflow_runs") if isinstance(response, dict) else None
        if not isinstance(runs, list) or response.get("total_count") != len(runs):
            raise WindowsCandidateBlocked("Incomplete Windows workflow run inventory")
        if not runs:
            return None
        if len(runs) != 1 or not isinstance(runs[0], dict):
            raise WindowsCandidateBlocked("Ambiguous Windows workflow run inventory")
        run = runs[0]
        run_id = run.get("id")
        if type(run_id) is not int or run_id <= 0:
            raise WindowsCandidateBlocked("Invalid Windows run ID")
        if run.get("status") in {"queued", "in_progress", "pending", "waiting", "requested"}:
            return None
        attempt = run.get("run_attempt")
        if type(attempt) is not int or attempt < ATTEMPT:
            raise WindowsCandidateBlocked("Invalid candidate workflow run attempt")
        # The staging intent remains bound to the same carrier. Every required
        # job must have passed in this exact attempt, including after a rerun.
        jobs = request(f"/actions/runs/{run_id}/attempts/{attempt}/jobs?per_page=100")
        return verify(run, jobs, run_id=run_id, run_attempt=attempt, carrier_sha=carrier,
                      workflow_sha=workflow_base, candidate_sha=candidate)
