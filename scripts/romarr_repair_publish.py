"""Publish an approved ROMarr repair PR through a fork-only GitHub App."""
from __future__ import annotations

import base64
import fcntl
import hashlib
import json
import os
from pathlib import Path
import re
import subprocess
import sys
import tempfile
import time
import urllib.error
import urllib.request

from romarr_fork_repair import (
    AFTER, FORK, REF, SHA, Blocked, git, git_tips, tree_entry,
    merge_tree, poll, remote_ref, resolved,
)

REPO = "TenchiMisaki/romarr"
REPO_ID = 1450491734
UPSTREAM_REPO = "BlizzHacker/romarr"
API = "https://api.github.com"
FORK_API = f"/repos/{REPO}"
PERMISSIONS = {"contents": "write", "pull_requests": "write", "workflows": "write",
               "actions": "read", "checks": "read"}
REQUIRED = {
    ".github/workflows/docker.yml": {"test", "fuse-smoke", "image", "image-browser"},
    ".github/workflows/windows.yml": {
        "source-smoke (3.11)", "source-smoke (3.13)", "Native desktop package and EXE proof",
    },
    ".github/workflows/fork-nas-smoke.yml": {
        "compose templates", "Synology SPK (spksrc)", "QNAP QPKG (QDK)", "Asustor APK (apkg-tools)",
    },
}
REQUIRED[".github/workflows/nas-packages.yml"] = set(
    REQUIRED[".github/workflows/fork-nas-smoke.yml"]
)
TRUSTED_WORKFLOWS = AFTER | {
    ".github/workflows/docker.yml": "64cf25ed3e31b8500ac2e61d198e0a4a4a55f9cb",
    ".github/workflows/windows.yml": "599ad3aa7190651713b46b97e3f4e9be1bf8e3a3",
}
SCANNER_DIGEST = "88f91962aa2f93ac6ab281d553b9e125f5197bbbce38f9f2437f7299c32e5509"
TITLE = "fix(ci): isolate fork NAS smoke checks from upstream packaging"
HOOK = """#!/bin/sh
set -eu
[ "$#" = 2 ] && [ "$1" = "$DESTINATION" ] && [ "$2" = "$DESTINATION" ] || exit 1
IFS=' ' read -r local_ref candidate remote_ref old
[ "$local_ref" = "$CANDIDATE" ] && [ "$candidate" = "$CANDIDATE" ] || exit 1
[ "$remote_ref" = "$TARGET_REF" ] && [ "$old" = "$EXPECTED_OLD" ] || exit 1
if IFS= read -r extra; then exit 1; fi
"""


class Hold(Blocked):
    """A required external result is incomplete or failed."""


class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


def request(path, token=None, method="GET", body=None):
    headers = {"Accept": "application/vnd.github+json", "X-GitHub-Api-Version": "2026-03-10",
               "User-Agent": "romarr-fork-repair", "Cache-Control": "no-cache"}
    if token:
        headers["Authorization"] = "Bearer " + token
    data = None
    if body is not None:
        data = json.dumps(body).encode("utf-8")
        headers["Content-Type"] = "application/json"
    req = urllib.request.Request(API + path, data=data, headers=headers, method=method)
    try:
        with urllib.request.build_opener(NoRedirect()).open(req, timeout=15) as response:
            return json.load(response)
    except urllib.error.HTTPError as exc:
        raise Blocked(f"GitHub {method} returned HTTP {exc.code}") from None
    except (OSError, ValueError):
        raise Blocked(f"GitHub {method} readback unavailable") from None


def app_token(config, key):
    def encoded(value):
        return base64.urlsafe_b64encode(value).rstrip(b"=")
    app_id, installation_id = config["app_id"], config["installation_id"]
    if any(type(value) is not int or value <= 0 for value in (app_id, installation_id)):
        raise Blocked("GitHub App identity is malformed")
    now = int(time.time())
    claims = json.dumps({"iat": now - 60, "exp": now + 540, "iss": str(app_id)}).encode()
    unsigned = encoded(b'{"alg":"RS256","typ":"JWT"}') + b"." + encoded(claims)
    signed = subprocess.run(
        ["openssl", "dgst", "-sha256", "-sign", str(key)], input=unsigned,
        capture_output=True, check=False, timeout=10,
    )
    if signed.returncode or not signed.stdout:
        raise Blocked("GitHub App credential could not sign")
    jwt = (unsigned + b"." + encoded(signed.stdout)).decode("ascii")
    installation = request(FORK_API + "/installation", jwt)
    if (installation["id"] != installation_id or installation["app_id"] != app_id
            or installation["account"]["login"] != "TenchiMisaki"
            or installation["repository_selection"] != "selected"):
        raise Blocked("GitHub App is not the expected selected-repository installation")
    token = request(f"/app/installations/{installation_id}/access_tokens", jwt, "POST",
                    {"repository_ids": [REPO_ID], "permissions": PERMISSIONS})["token"]
    # Treat GitHub installation tokens as opaque. Validate header safety only.
    if not isinstance(token, str) or not re.fullmatch(r"[A-Za-z0-9._~+/-]+=*", token):
        raise Blocked("GitHub issued an unexpected access token")
    scope = request("/installation/repositories", token)
    if scope["total_count"] != 1 or [r["id"] for r in scope["repositories"]] != [REPO_ID]:
        raise Blocked("GitHub App token scope is not confined to the fork")
    return token


def verify_sources(repo, token, evidence):
    fork, upstream = evidence["fork_sha"], evidence["upstream_sha"]
    target = request(FORK_API, token)
    source = request(f"/repos/{UPSTREAM_REPO}", token)
    if (target.get("id") != REPO_ID or target.get("full_name") != REPO
            or target.get("private") is not False or target.get("fork") is not True
            or target.get("parent", {}).get("full_name") != UPSTREAM_REPO
            or source.get("full_name") != UPSTREAM_REPO or source.get("private") is not False
            or any(record.get("default_branch") != "main" for record in (target, source))):
        raise Blocked("public fork or upstream identity changed")
    branch = request(FORK_API + "/branches/main", token)
    rules = request(FORK_API + "/rules/branches/main", token)
    if (branch.get("name") != "main" or branch.get("protected") is not True
            or branch.get("protection", {}).get("enabled") is not False
            or branch.get("commit", {}).get("sha") != fork
            or len(rules) != 2 or {r.get("type") for r in rules} != {"deletion", "non_fast_forward"}
            or any(r.get("ruleset_id") != 27294472 or r.get("ruleset_source") != REPO for r in rules)):
        raise Blocked("fork protection policy or expected fork head changed")
    official = request(f"/repos/{UPSTREAM_REPO}/git/ref/heads/main", token)
    if official.get("object", {}).get("sha") != upstream or git_tips(repo) != (fork, upstream):
        raise Blocked("source tips changed after validation")


def scan_repair(repo, scanner, evidence):
    digest = hashlib.sha256(scanner.read_bytes()).hexdigest()
    if digest != SCANNER_DIGEST:
        raise Blocked("pinned scanner checksum differs")
    with tempfile.TemporaryDirectory(prefix="romarr-repair-scan-") as directory:
        work = Path(directory)
        for path, blob in AFTER.items():
            (work / Path(path).name).write_bytes(git(repo, "cat-file", "blob", blob).stdout)
        (work / "outgoing.patch").write_bytes(git(
            repo, "diff", "--no-ext-diff", "--no-textconv", "--binary",
            evidence["fork_sha"], evidence["repair_sha"], "--",
        ).stdout)
        result = subprocess.run([str(scanner), "dir", "--redact=100", "--no-banner", str(work)],
                                cwd=work, env={"PATH": os.defpath, "HOME": directory},
                                capture_output=True, check=False, timeout=60)
        if result.returncode:
            raise Blocked("repair secret scan failed or reported a finding")


def guarded_push(repo, token, commit, target, old):
    if not SHA.fullmatch(commit) or not SHA.fullmatch(old):
        raise Blocked("push object or expected ref is invalid")
    with tempfile.TemporaryDirectory(prefix="romarr-repair-push-") as directory:
        hook = Path(directory) / "pre-push"
        hook.write_text(HOOK, encoding="ascii")
        hook.chmod(0o700)
        basic = base64.b64encode(("x-access-token:" + token).encode("ascii")).decode("ascii")
        env = {
            "DESTINATION": FORK, "CANDIDATE": commit, "TARGET_REF": target, "EXPECTED_OLD": old,
            "GIT_CONFIG_COUNT": "1", "GIT_CONFIG_KEY_0": "http.https://github.com/.extraHeader",
            "GIT_CONFIG_VALUE_0": "Authorization: Basic " + basic,
        }
        outcome = git(repo, "-c", f"core.hooksPath={directory}", "push", "--no-follow-tags",
                      "--recurse-submodules=no", FORK, f"{commit}:{target}", allow=(1, 128),
                      env_extra=env)
    return outcome.returncode == 0


def unique_pr(branch, evidence, token):
    pulls = request(FORK_API + f"/pulls?state=all&base=main&head=TenchiMisaki:{branch}&per_page=30", token)
    if len(pulls) > 1:
        raise Blocked("more than one repair PR matched the pinned branch")
    if not pulls:
        return None
    number = pulls[0]["number"]
    if type(number) is not int or number <= 0:
        raise Blocked("unexpected repair PR number")
    pr = request(FORK_API + f"/pulls/{number}", token)
    if (pr["head"]["repo"]["id"] != REPO_ID or pr["base"]["repo"]["id"] != REPO_ID
            or pr["head"]["ref"] != branch or pr["head"]["sha"] != evidence["repair_sha"]
            or pr["base"]["ref"] != "main" or pr["base"]["sha"] != evidence["fork_sha"]
            or pr["state"] != "open" or pr["draft"] is not False):
        raise Blocked("existing repair PR identity, source, or state changed")
    return pr


def exact_checks(pr, token):
    head = pr["head"]["sha"]
    runs = request(FORK_API + f"/actions/runs?event=pull_request&head_sha={head}&per_page=100", token)
    records = runs["workflow_runs"]
    if runs["total_count"] > len(records):
        raise Blocked("workflow evidence truncated")
    for path, required_jobs in REQUIRED.items():
        matching = [run for run in records if run["path"] == path]
        if len(matching) != 1:
            raise Hold("pending or ambiguous required workflow evidence")
        run = matching[0]
        if (run["head_sha"] != head or run["head_branch"] != pr["head"]["ref"]
                or run["head_repository"]["id"] != REPO_ID or run["event"] != "pull_request"
                or run["run_attempt"] != 1):
            raise Hold("required workflow source or attempt changed")
        if run["status"] != "completed" or run["conclusion"] != "success":
            raise Hold("required workflow pending or failed")
        page = request(FORK_API + f"/actions/runs/{run['id']}/attempts/1/jobs?per_page=100", token)
        jobs = page["jobs"]
        indexed = {job["name"]: job for job in jobs}
        if (page["total_count"] != len(jobs) or len(jobs) != len(indexed)
                or not required_jobs <= set(indexed)):
            raise Hold("required job evidence missing, duplicated, or truncated")
        if any(indexed[name]["head_sha"] != head or indexed[name]["run_id"] != run["id"]
               or indexed[name]["status"] != "completed"
               or indexed[name]["conclusion"] != "success" for name in required_jobs):
            raise Hold("required job pending, failed, or on another revision")
    page = request(FORK_API + f"/commits/{head}/check-runs?per_page=100", token)
    checks = page["check_runs"]
    entries = [check for check in checks if check["name"] == "CodeQL"]
    if (page["total_count"] > len(checks) or len(entries) != 1
            or entries[0]["app"]["slug"] != "github-advanced-security"
            or entries[0]["head_sha"] != head or entries[0]["conclusion"] != "success"
            or entries[0]["status"] != "completed"):
        raise Hold("exact-head CodeQL evidence pending or failed")


def claim(path):
    try:
        with path.open("x", encoding="ascii") as record:
            record.write("attempted\n")
            record.flush()
            os.fsync(record.fileno())
        directory = os.open(path.parent, os.O_RDONLY | os.O_DIRECTORY)
        try:
            os.fsync(directory)
        finally:
            os.close(directory)
    except FileExistsError:
        raise Blocked("a prior write attempt needs independent readback; no duplicate write") from None


def publish(repo, state, credentials, evidence):
    with (credentials / "app.json").open(encoding="utf-8") as stream:
        config = json.load(stream)
    if any(tree_entry(repo, evidence["repair_sha"], path) != blob
           for path, blob in TRUSTED_WORKFLOWS.items()):
        raise Blocked("the reviewed CI workflow tree changed")
    scan_repair(repo, Path(config["gitleaks"]), evidence)
    token = app_token(config, credentials / "app.pem")
    verify_sources(repo, token, evidence)
    branch, head, fork = evidence["branch"], evidence["repair_sha"], evidence["fork_sha"]
    staging = state / evidence["repair_sha"]
    staging.mkdir(mode=0o700, exist_ok=True)
    ref = f"refs/heads/{branch}"
    staged = remote_ref(repo, FORK, ref)
    if staged is None:
        verify_sources(repo, token, evidence)
        claim(staging / "branch-attempt")
        guarded_push(repo, token, head, ref, "0" * 40)
    if remote_ref(repo, FORK, ref) != head:
        raise Blocked("repair staging ref could not be verified")
    pr = unique_pr(branch, evidence, token)
    if pr is None:
        verify_sources(repo, token, evidence)
        claim(staging / "pr-attempt")
        request(FORK_API + "/pulls", token, "POST", {
            "title": TITLE, "head": branch, "base": "main",
            "body": "Applies the previously reviewed NAS workflow isolation from fork #49. "
                    "The exact conflict and clean follow-on merge were independently replayed. "
                    "Required NAS, Linux, Docker, Windows, and CodeQL checks gate publication.\n\n"
                    f"Fork: `{fork}`\nUpstream: `{evidence['upstream_sha']}`\nRepair: `{head}`",
        })
        pr = unique_pr(branch, evidence, token)
    if pr is None:
        raise Blocked("repair PR creation is not confirmed")
    number = pr["number"]
    if type(number) is not int or number <= 0:
        raise Blocked("unexpected repair PR number")
    try:
        exact_checks(pr, token)
    except Hold as exc:
        return {"status": "repair-pr-held", "pr": number, "reason": str(exc), "write_performed": False}
    merge_ref = f"refs/pull/{number}/merge"
    # GitHub's evaluated merge object is fetched by exact PR ref, then compared
    # against independently computed tree and parents before any branch update.
    merge_oid = pr.get("merge_commit_sha")
    if pr.get("mergeable") is not True or not isinstance(merge_oid, str) or not SHA.fullmatch(merge_oid):
        raise Hold("GitHub PR merge tree is unavailable")
    git(repo, "fetch", "--no-tags", FORK, merge_ref)
    actual = git(repo, "rev-parse", "FETCH_HEAD").stdout.decode().strip()
    parents = git(repo, "rev-list", "--parents", "-1", actual).stdout.decode().split()
    clean, tree, _ = merge_tree(repo, fork, head)
    observed_tree = git(repo, "rev-parse", f"{actual}^{{tree}}").stdout.decode().strip()
    if (not clean or actual != merge_oid or parents != [actual, fork, head]
            or tree != evidence["repair_tree_sha"] or observed_tree != tree):
        raise Blocked("GitHub PR merge differs from the inspected fork repair")
    verify_sources(repo, token, evidence)
    fresh_pr = unique_pr(branch, evidence, token)
    if not fresh_pr or fresh_pr.get("merge_commit_sha") != actual or fresh_pr.get("mergeable") is not True:
        raise Blocked("repair PR source changed before publication")
    exact_checks(fresh_pr, token)
    if git_tips(repo) != (fork, evidence["upstream_sha"]):
        raise Blocked("source tips changed immediately before publication")
    claim(staging / "main-attempt")
    guarded_push(repo, token, actual, REF, fork)
    for attempt in range(4):
        if attempt:
            time.sleep(2)
        current = request(FORK_API + "/git/ref/heads/main", token)["object"]["sha"]
        merged = request(FORK_API + f"/pulls/{number}", token)
        if current == actual and merged.get("merged") is True and merged.get("merge_commit_sha") == actual:
            return {"status": "repair-pr-merged", "pr": number, "merge_sha": actual, "write_performed": True}
        if current not in (fork, actual):
            break
    raise Blocked("repair merge could not be confirmed by readback; no duplicate write")


def main():
    state = Path(sys.argv[1]).resolve(strict=True)
    credentials = Path(os.environ["CREDENTIALS_DIRECTORY"])
    repo = state / "source.git"
    with (state / "live.lock").open("a", encoding="ascii") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        evidence = poll(repo)
        if evidence["status"] == "repair-ready":
            evidence = evidence | publish(repo, state, credentials, evidence)
    print(json.dumps(evidence, sort_keys=True), flush=True)


if __name__ == "__main__":
    try:
        main()
    except (Blocked, KeyError, ValueError, OSError, subprocess.SubprocessError) as exc:
        reason = str(exc) if isinstance(exc, Blocked) else "repair credentials, evidence, or state unavailable"
        print(json.dumps({"status": "repair-publication-held", "reason": reason}), flush=True)
        raise SystemExit(2) from None
