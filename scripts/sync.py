#!/usr/bin/env python3
"""Safely fast-forward ONLY TenchiMisaki/romarr:main to BlizzHacker/romarr:main."""

import datetime as dt
import json
import os
import re
import subprocess
import sys
import tempfile
import time
import urllib.error
import urllib.parse
import urllib.request

UPSTREAM = "BlizzHacker/romarr"
FORK = "TenchiMisaki/romarr"
AUTOMATION_REPO = "TenchiMisaki/romarr-fork-sync"
BRANCH = "main"
API = "https://api.github.com"
SHA_RE = re.compile(r"^[0-9a-f]{40}$")
START = time.monotonic()


class SyncBlocked(RuntimeError):
    """Unsafe state or unavailable verification. Never write in this state."""


class RejectRedirect(urllib.request.HTTPRedirectHandler):
    """Never forward the publishing token to a redirected URL."""

    def redirect_request(self, req, fp, code, msg, hdrs, newurl):
        raise SyncBlocked("GitHub API redirect refused")


def now():
    return dt.datetime.now().astimezone().isoformat(timespec="seconds")


def sha(value, label):
    if not isinstance(value, str) or not SHA_RE.fullmatch(value):
        raise SyncBlocked(f"invalid {label} SHA; refusing to sync")
    return value


def api(method, path, token, payload=None):
    if not path.startswith("/repos/"):
        raise SyncBlocked("unexpected API path")
    data = None if payload is None else json.dumps(payload, separators=(",", ":")).encode("utf-8")
    req = urllib.request.Request(
        API + path,
        data=data,
        method=method,
        headers={
            "Accept": "application/vnd.github+json",
            "Authorization": f"Bearer {token}",
            "X-GitHub-Api-Version": "2022-11-28",
            "User-Agent": "romarr-fork-sync-safety-gate",
            **({"Content-Type": "application/json"} if data is not None else {}),
        },
    )
    opener = urllib.request.build_opener(RejectRedirect())
    attempts = 3 if method == "GET" else 1  # Never retry a potentially applied write.
    for attempt in range(1, attempts + 1):
        try:
            with opener.open(req, timeout=15) as response:
                if response.geturl() != API + path:
                    raise SyncBlocked("Unexpected GitHub API response URL")
                return json.loads(response.read().decode("utf-8"))
        except urllib.error.HTTPError as ex:
            transient = ex.code == 429 or 500 <= ex.code <= 504
            if not transient or attempt == attempts:
                raise SyncBlocked(f"GitHub {method} request failed with HTTP {ex.code}") from None
        except (urllib.error.URLError, TimeoutError) as ex:
            if attempt == attempts:
                raise SyncBlocked(f"GitHub {method} request could not complete: {type(ex).__name__}") from None
        delay = 2 ** attempt
        print(f"Transient GitHub read failure: retry {attempt}/{attempts - 1} in {delay}s (elapsed {time.monotonic()-START:.1f}s)", flush=True)
        time.sleep(delay)
    raise SyncBlocked("GitHub read unavailable")


def get_repository(name, token):
    data = api("GET", f"/repos/{name}", token)
    if data.get("full_name") != name or data.get("default_branch") != BRANCH or data.get("archived"):
        raise SyncBlocked(f"repository identity/default branch mismatch: {name}")
    if name == FORK:
        if data.get("fork") is not True or (data.get("parent") or {}).get("full_name") != UPSTREAM:
            raise SyncBlocked("fork parent identity mismatch")
    return data


def get_head(name, token):
    value = api("GET", f"/repos/{name}/branches/{BRANCH}", token)
    if value.get("name") != BRANCH:
        raise SyncBlocked(f"branch name mismatch: {name}")
    return sha((value.get("commit") or {}).get("sha"), name)


def classify(upstream_sha, fork_sha, compare):
    """Pure read-only classification. Conservative on missing/unexpected fields."""
    upstream_sha, fork_sha = sha(upstream_sha, "upstream"), sha(fork_sha, "fork")
    status = compare.get("status")
    ahead, behind = compare.get("ahead_by"), compare.get("behind_by")
    base = (compare.get("base_commit") or {}).get("sha")
    common = (compare.get("merge_base_commit") or {}).get("sha")
    if (base != upstream_sha or type(ahead) is not int or type(behind) is not int
            or ahead < 0 or behind < 0):
        raise SyncBlocked("compare result differs from branch heads or lacks counts")
    if upstream_sha == fork_sha and status == "identical" and ahead == behind == 0:
        return "identical"
    if status == "behind" and ahead == 0 and behind > 0 and common == fork_sha:
        return "fast-forward"
    if status == "ahead" and ahead > 0 and behind == 0 and common == upstream_sha:
        return "ahead-noop"
    if (status == "diverged" and ahead > 0 and behind > 0
            and upstream_sha != fork_sha and isinstance(common, str)
            and SHA_RE.fullmatch(common)
            and common not in (upstream_sha, fork_sha)):
        return "diverged-noop"
    if status == "ahead":
        raise SyncBlocked("ahead-only comparison has invalid counts or ancestry")
    raise SyncBlocked(f"ambiguous compare status ({status}); refusing to sync")


def preview_outgoing_history(up, fork):
    """Fetch the pinned public trees without credentials and inventory the range."""
    from scripts.collect_source_evidence import git_env
    from scripts.fast_forward_history_gate import HistoryGateBlocked, inventory
    from scripts.scan_fast_forward import scan

    with tempfile.TemporaryDirectory(prefix="romarr-ff-preview-") as workspace:
        def git(*args):
            try:
                return subprocess.run(
                    ["git", "-C", workspace, *args], env=git_env(),
                    input=b"", capture_output=True, timeout=60, check=True,
                ).stdout.decode("ascii").strip()
            except (subprocess.SubprocessError, OSError, UnicodeError) as error:
                raise SyncBlocked("public Git preview unavailable: " + type(error).__name__) from None

        git("init", "--quiet")
        git("fetch", "--quiet", "--no-tags", f"https://github.com/{UPSTREAM}.git",
            f"refs/heads/{BRANCH}:refs/preflight/upstream")
        git("fetch", "--quiet", "--no-tags", f"https://github.com/{FORK}.git",
            f"refs/heads/{BRANCH}:refs/preflight/fork")
        if git("rev-parse", "refs/preflight/upstream") != up or git(
                "rev-parse", "refs/preflight/fork") != fork:
            raise SyncBlocked("public Git refs differ from pinned API refs")
        git("checkout", "--quiet", "--detach", up)
        try:
            evidence = inventory(workspace, fork, up)
            evidence.update(scan(workspace, fork, up))
            evidence["content_scanned"] = True
            return evidence
        except (HistoryGateBlocked, ValueError, OSError, subprocess.SubprocessError) as error:
            raise SyncBlocked("trusted fast-forward preview failed: " + type(error).__name__) from None


def main():
    print("================ PREFLIGHT CHECK ================", flush=True)
    print(f"Script: scripts/sync.py | Start: {now()}", flush=True)
    print(f"Expected runner repository: {AUTOMATION_REPO}", flush=True)
    print(f"Detected runner repository: {os.getenv('GITHUB_REPOSITORY', '<missing>')}", flush=True)
    print(f"Expected upstream: {UPSTREAM}:{BRANCH}; fork: {FORK}:{BRANCH}", flush=True)
    print(f"Event: {os.getenv('GITHUB_EVENT_NAME', '<missing>')}", flush=True)
    if os.getenv("GITHUB_REPOSITORY") != AUTOMATION_REPO:
        raise SyncBlocked("wrong GitHub Actions repository; no writes permitted")
    if os.getenv("GITHUB_EVENT_NAME") not in ("schedule", "workflow_dispatch"):
        raise SyncBlocked("unexpected event; no writes permitted")
    token = os.getenv("ROMARR_FORK_TOKEN")
    if not token:
        raise SyncBlocked("ROMARR_FORK_TOKEN secret not configured")
    upstream_info = get_repository(UPSTREAM, token)
    fork_info = get_repository(FORK, token)
    print(f"Verified: {upstream_info['full_name']} -> {fork_info['full_name']} (fork parent matches)", flush=True)
    up = get_head(UPSTREAM, token)
    fork = get_head(FORK, token)
    compare_path = f"/repos/{UPSTREAM}/compare/{up}...TenchiMisaki:{fork}"
    comparison = api("GET", compare_path, token)
    action = classify(up, fork, comparison)
    print(f"Upstream SHA: {up}; fork SHA: {fork}; classification: {action}", flush=True)
    if action == "identical":
        print("PASS: already synchronized; no write", flush=True)
        return
    if action == "ahead-noop":
        print("PASS: fork is ahead-only; fork commits preserved; no write", flush=True)
        return
    if action == "diverged-noop":
        # Stable, verified divergence is an expected NO-WRITE terminal outcome.
        # A separate read-only status watch reports fork divergence as FAIL.
        # Recheck both tips before issuing a zero-exit result: never mask
        # changed source refs, unavailable reads, or other SyncBlocked faults.
        if get_head(UPSTREAM, token) != up or get_head(FORK, token) != fork:
            raise SyncBlocked("diverged refs changed during read-only verification")
        print(f"::warning::ROMarr fork main DIVERGED (ahead {comparison['ahead_by']}, behind {comparison['behind_by']}); no write; both histories preserved; review independently", flush=True)
        print("WARN: verified stable divergence; expected no-write outcome, NOT synchronized; independent status watch remains FAIL", flush=True)
        return
    if os.getenv("SYNC_DRY_RUN", "false").lower() == "true":
        evidence = preview_outgoing_history(up, fork)
        print("PASS: DRY RUN; outgoing Git history inventoried and secret-scanned; no write", flush=True)
        print("Read-only history evidence: " + json.dumps(evidence, sort_keys=True), flush=True)
        return
    if os.getenv("SYNC_ENABLED", "false").lower() != "true":
        print("PASS: automatic writes are DISARMED; no write. Set ROMARR_SYNC_ENABLED=true only after dry-run acceptance.", flush=True)
        return
    # Public fork-main writes require an accepted, independently verified
    # outgoing-history privacy/secret gate. The current scheduled runner does
    # not yet implement that gate; do not infer acceptance from an Actions
    # variable, previous source tests, or a read-only path preflight.
    raise SyncBlocked(
        "public fast-forward security gate not integrated; preserving fork main"
    )
    # Recheck identities and exact current tips immediately before the one permitted write.
    get_repository(UPSTREAM, token)
    get_repository(FORK, token)
    if get_head(UPSTREAM, token) != up or get_head(FORK, token) != fork:
        raise SyncBlocked("branch moved during preflight; retry on next scheduled run")
    print("APPLY: non-force fast-forward only (never rebase, force push or merge)", flush=True)
    api("PATCH", f"/repos/{FORK}/git/refs/heads/{BRANCH}", token, {"sha": up, "force": False})
    observed = get_head(FORK, token)
    if observed != up:
        raise SyncBlocked(f"post-update fork head differs from target ({observed}); manual review needed")
    print(f"PASS: fork main fast-forwarded and independently read back to {up}", flush=True)


if __name__ == "__main__":
    try:
        main()
    except SyncBlocked as error:
        print(f"BLOCKED: {error}", flush=True)
        sys.exit(2)
    except Exception as error:
        print(f"COLLECTION FAILED: unexpected {type(error).__name__}; no automatic retry of writes", flush=True)
        sys.exit(3)
    finally:
        print("================ DIAGNOSTIC FINISH ================", flush=True)
        print(f"Finish: {now()} | Elapsed: {time.monotonic()-START:.1f}s", flush=True)
