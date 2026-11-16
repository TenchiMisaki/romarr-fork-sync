#!/usr/bin/env python3
"""Read-only dual-channel GitHub source observations; no publication capability.

This collector uses HTTPS Git ls-remote and separate GitHub REST endpoints.
It has no write token, never imports candidate code, never updates a ref, and
does not turn a matching observation into authorization to publish.
"""
import argparse
import datetime as dt
import json
import os
import re
import subprocess
import sys
import time
import urllib.error
import urllib.request

from scripts.source_snapshot_gate import (
    UPSTREAM, FORK, REPOS, SourceEvidenceBlocked,
    validate_stable_source_snapshots,
)

API = "https://api.github.com"
SHA = re.compile(r"[0-9a-f]{40}\Z")
EXPECTED_REF = "refs/heads/main"
USER_AGENT = "romarr-private-source-evidence-readonly"
MAX_RESPONSE = 1024 * 1024


class RejectRedirect(urllib.request.HTTPRedirectHandler):
    """Refuse redirects before an untrusted destination is contacted."""

    def redirect_request(self, req, fp, code, msg, hdrs, newurl):
        raise SourceEvidenceBlocked("REST redirect refused")


def git_env():
    # Ignore inherited repository, object-store, config and credential overrides.
    return {
        "PATH": os.environ.get("PATH", ""),
        "HOME": "/nonexistent",
        "GIT_CONFIG_NOSYSTEM": "1",
        "GIT_CONFIG_GLOBAL": "/dev/null",
        "GIT_TERMINAL_PROMPT": "0",
        "GIT_ASKPASS": "/bin/false",
        "GIT_CONFIG_COUNT": "1",
        "GIT_CONFIG_KEY_0": "credential.helper",
        "GIT_CONFIG_VALUE_0": "",
    }


def git_tip(repository):
    if repository not in REPOS:
        raise SourceEvidenceBlocked("Unexpected Git repository")
    command = [
        "git", "-c", "protocol.version=2", "ls-remote", "--exit-code",
        "--heads", "https://github.com/" + repository + ".git", EXPECTED_REF,
    ]
    try:
        result = subprocess.run(
            command, env=git_env(), input=b"", capture_output=True,
            timeout=30, check=True,
        )
    except (subprocess.SubprocessError, OSError) as error:
        raise SourceEvidenceBlocked(
            "Git transport collection unavailable: " + type(error).__name__
        ) from None
    data = result.stdout
    lines = data.splitlines()
    if len(lines) != 1:
        # Count only; never echo arbitrary remote output into workflow logs.
        raise SourceEvidenceBlocked(
            "Expected one exact Git main ref; observed count=" + str(len(lines))
        )
    try:
        sha, ref = lines[0].decode("ascii").split("\t")
    except (UnicodeError, ValueError):
        raise SourceEvidenceBlocked("Malformed Git ref observation") from None
    if not SHA.fullmatch(sha) or ref != EXPECTED_REF:
        raise SourceEvidenceBlocked("Git main identity mismatch")
    return sha


def github_json(path):
    if not path.startswith("/repos/") or "?" in path or "#" in path:
        raise SourceEvidenceBlocked("Unexpected API read path")
    request = urllib.request.Request(
        API + path,
        headers={
            "Accept": "application/vnd.github+json",
            "User-Agent": USER_AGENT,
            "X-GitHub-Api-Version": "2022-11-28",
            "Cache-Control": "no-cache",
        },
        method="GET",
    )
    try:
        # A final-URL check alone cannot detect a redirect chain that
        # leaves and subsequently returns to the original API endpoint.
        opener = urllib.request.build_opener(RejectRedirect())
        with opener.open(request, timeout=20) as response:
            if response.status != 200 or response.geturl() != API + path:
                raise SourceEvidenceBlocked("Unexpected API response/redirect")
            payload = response.read(MAX_RESPONSE + 1)
    except (urllib.error.URLError, TimeoutError, OSError) as error:
        raise SourceEvidenceBlocked(
            "REST collection unavailable: " + type(error).__name__
        ) from None
    if len(payload) > MAX_RESPONSE:
        raise SourceEvidenceBlocked("REST response exceeds size limit")
    try:
        item = json.loads(payload)
    except (UnicodeError, ValueError):
        raise SourceEvidenceBlocked("Invalid REST JSON response") from None
    if not isinstance(item, dict):
        raise SourceEvidenceBlocked("Unexpected REST object type")
    return item


def rest_tip(repository, get_json=github_json):
    if repository not in REPOS:
        raise SourceEvidenceBlocked("Unexpected REST repository")
    info = get_json("/repos/" + repository)
    if (info.get("full_name") != repository or
            info.get("default_branch") != "main" or
            info.get("archived") is True):
        raise SourceEvidenceBlocked("REST repository identity/default mismatch")
    if repository == FORK:
        parent = info.get("parent")
        if info.get("fork") is not True or not isinstance(parent, dict) or (
                parent.get("full_name") != UPSTREAM):
            raise SourceEvidenceBlocked("Fork-parent identity mismatch")
    ref = get_json("/repos/" + repository + "/git/ref/heads/main")
    obj = ref.get("object")
    if (ref.get("ref") != EXPECTED_REF or not isinstance(obj, dict)
            or obj.get("type") != "commit" or
            not isinstance(obj.get("sha"), str) or
            not SHA.fullmatch(obj["sha"])):
        raise SourceEvidenceBlocked("REST Git ref identity mismatch")
    return ref["ref"], obj["sha"]


def observe_once(read_git=git_tip, read_rest=rest_tip):
    data = {}
    for repository in REPOS:
        git_sha = read_git(repository)
        rest_ref, rest_sha = read_rest(repository)
        data[repository] = {
            "repository": repository,
            "git_sha": git_sha,
            "rest_ref": rest_ref,
            "rest_sha": rest_sha,
        }
    return data


def collect_two(read_once=observe_once, pause=time.sleep):
    first = read_once()
    pause(2)
    second = read_once()
    result = validate_stable_source_snapshots([first, second])
    # The gate has checked two channels, but a caller-supplied snapshot
    # or standalone invocation cannot attest to publisher trust boundaries.
    return result


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--read-only", action="store_true", required=True)
    args = parser.parse_args()
    start = time.monotonic()
    print("================ PREFLIGHT CHECK ================", flush=True)
    print("Script: collect_source_evidence.py", flush=True)
    print("Expected: public upstream and personal fork, main; HTTPS Git + public REST", flush=True)
    print("GitHub publishing credentials: not requested; write operations: disabled", flush=True)
    print("Local start: " + dt.datetime.now().astimezone().isoformat(), flush=True)
    try:
        result = collect_two()
        print("PASS: two stable read-only Git/REST snapshots", flush=True)
        print("Upstream: " + result["upstream_sha"], flush=True)
        print("Fork: " + result["fork_sha"], flush=True)
        print("Publisher authorized: NO; independent publisher attestation: NOT TESTED", flush=True)
    except SourceEvidenceBlocked as error:
        # Do not echo network exception details or remote-supplied payloads.
        print("BLOCKED: " + str(error), flush=True)
        return 2
    finally:
        print("================ DIAGNOSTIC FINISH ================", flush=True)
        print("Local finish: " + dt.datetime.now().astimezone().isoformat()
              + "; elapsed_seconds=" + str(round(time.monotonic() - start, 2)), flush=True)
    return 0


if __name__ == "__main__":
    sys.exit(main())
