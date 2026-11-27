"""Read and verify a private ForkSync artifact with an Actions read token."""
import argparse
from http.client import HTTPException
import json
import os
from pathlib import Path
import re
import subprocess
import tempfile
import urllib.error
import urllib.parse
import urllib.request

from scripts.acceptance_receipts import AcceptanceReceiptBlocked, SHA
from scripts.candidate_artifact_evidence import ARCHIVE_LIMIT, EXACT_IDENTITIES, collect_candidate_artifact
from scripts.read_acceptance_receipt import _authenticated_get, _github_get_request, _read_github_json

PUBLIC_SOURCES = {
    "fork_sha": "https://api.github.com/repos/TenchiMisaki/romarr",
    "upstream_sha": "https://api.github.com/repos/BlizzHacker/romarr",
}
PUBLIC_GIT_SOURCES = {
    "fork_sha": "https://github.com/TenchiMisaki/romarr.git",
    "upstream_sha": "https://github.com/BlizzHacker/romarr.git",
}


def read_public_git_main(url):
    """Read the advertised public main tip without inherited Git credentials or config."""
    if url not in PUBLIC_GIT_SOURCES.values():
        raise AcceptanceReceiptBlocked("Unexpected public Git repository")
    try:
        with tempfile.TemporaryDirectory(prefix="romarr-public-git-") as directory:
            result = subprocess.run(
                ["git", "-c", "credential.helper=", "-c", "http.followRedirects=false", "ls-remote",
                 "--exit-code", "--refs", url, "refs/heads/main"], cwd=directory,
                env={"PATH": os.defpath, "HOME": directory, "XDG_CONFIG_HOME": directory,
                     "GIT_TERMINAL_PROMPT": "0", "GIT_CONFIG_NOSYSTEM": "1", "GIT_CONFIG_GLOBAL": os.devnull},
                capture_output=True, text=True, timeout=20, check=False,
            )
    except (OSError, subprocess.SubprocessError):
        raise AcceptanceReceiptBlocked("Public Git ref lookup failed") from None
    ref = re.fullmatch(r"([0-9a-f]{40})\trefs/heads/main\n", result.stdout)
    if result.returncode or not ref:
        raise AcceptanceReceiptBlocked("Public Git main ref could not be verified")
    return ref[1]


def verify_current_sources(expected, read_request=_read_github_json):
    """Require the exact current public main refs without using a private token."""
    for key, root in PUBLIC_SOURCES.items():
        expected_sha = expected.get(key)
        if not isinstance(expected_sha, str) or not SHA.fullmatch(expected_sha):
            raise AcceptanceReceiptBlocked("Missing pinned public source identity: " + key)
        request = urllib.request.Request(
            root + "/git/ref/heads/main", method="GET", headers={
                "Accept": "application/vnd.github+json",
                "Cache-Control": "no-cache",
                "X-GitHub-Api-Version": "2022-11-28",
            },
        )
        record = read_request(request)
        obj = record.get("object") if isinstance(record, dict) else None
        observed = obj.get("sha") if isinstance(obj, dict) else None
        if (not isinstance(observed, str) or not SHA.fullmatch(observed)
                or record.get("ref") != "refs/heads/main"
                or record.get("url") != root + "/git/refs/heads/main"
                or obj.get("type") != "commit"
                or obj.get("url") != root + "/git/commits/" + observed):
            raise AcceptanceReceiptBlocked("GitHub public source ref identity mismatch: " + key)
        if observed != expected_sha:
            raise AcceptanceReceiptBlocked("Public main moved; candidate is stale: " + key)


def verify_current_candidate(expected, collect, check_sources=verify_current_sources):
    """Require matching refs before and after collecting candidate evidence."""
    check_sources(expected)
    evidence = collect()
    check_sources(expected)
    return {**evidence, "public_rest_refs_matched_before_and_after": True}


def verify_public_source_agreement(expected, read_request=_read_github_json, read_git=read_public_git_main):
    """Require the verified source pair to agree independently over REST and Git."""
    verify_current_sources(expected, read_request)
    for key, remote in PUBLIC_GIT_SOURCES.items():
        if read_git(remote) != expected[key]:
            raise AcceptanceReceiptBlocked("Public Git and REST tips disagree: " + key)


def verify_git_and_rest_candidate(expected, collect):
    result = verify_current_candidate(expected, collect, verify_public_source_agreement)
    return {**result, "public_git_rest_refs_matched_before_and_after": True}


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


def _artifact_storage_url(location):
    try:
        url = urllib.parse.urlsplit(location)
        host = url.hostname or ""
        approved_host = host == "results-receiver.actions.githubusercontent.com" or re.fullmatch(
            r"[a-z0-9]{3,24}\.blob\.core\.windows\.net", host,
        )
        if (url.scheme == "https" and approved_host and url.netloc == host
                and url.path.startswith("/") and not url.fragment and url.query):
            return location
    except (TypeError, ValueError):
        pass
    raise AcceptanceReceiptBlocked("Unapproved artifact storage redirect")


def download_artifact(artifact_id, size, destination, token):
    """Fetch a signed URL once, then fetch the bounded ZIP without authorization headers."""
    if type(artifact_id) is not int or artifact_id < 1 or type(size) is not int or not 1 <= size <= ARCHIVE_LIMIT:
        raise AcceptanceReceiptBlocked("Invalid artifact download identity or size")
    request = _github_get_request(f"/actions/artifacts/{artifact_id}/zip", token)
    opener = urllib.request.build_opener(_NoRedirect())
    try:
        with opener.open(request, timeout=20):
            raise AcceptanceReceiptBlocked("Expected GitHub artifact redirect")
    except urllib.error.HTTPError as error:
        with error:
            if error.code != 302:
                raise AcceptanceReceiptBlocked("GitHub artifact redirect request failed") from None
            locations = error.headers.get_all("Location", [])
            if len(locations) != 1:
                raise AcceptanceReceiptBlocked("GitHub artifact redirect location is missing or ambiguous") from None
            url = _artifact_storage_url(locations[0])
    except (urllib.error.URLError, TimeoutError):
        raise AcceptanceReceiptBlocked("GitHub artifact redirect request failed") from None

    # A fresh request is essential: the GitHub token belongs only on api.github.com.
    request = urllib.request.Request(url, method="GET")
    try:
        with opener.open(request, timeout=30) as response, destination.open("xb") as output:
            if response.status != 200:
                raise AcceptanceReceiptBlocked("Artifact storage returned an unexpected status")
            remaining = size
            while remaining:
                block = response.read(min(1024 * 1024, remaining))
                if not block:
                    raise AcceptanceReceiptBlocked("Artifact download ended before its verified size")
                output.write(block)
                remaining -= len(block)
            if response.read(1):
                raise AcceptanceReceiptBlocked("Artifact download exceeds its verified size")
    except AcceptanceReceiptBlocked:
        raise
    except (OSError, ValueError, HTTPException):
        raise AcceptanceReceiptBlocked("Artifact ZIP download failed") from None
    return destination


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--run-id", required=True, type=int)
    parser.add_argument("--expected-head", required=True, help="Independently reviewed ForkSync workflow commit")
    parser.add_argument("--release-trial", action="store_true", help="Check proposed version-only trial eligibility")
    for identity in EXACT_IDENTITIES:
        parser.add_argument("--" + identity.replace("_", "-"), required=True)
    args = parser.parse_args(argv)
    token = os.environ.get("ROMARR_ACTIONS_READ_TOKEN", "")
    expected = {key: getattr(args, key) for key in EXACT_IDENTITIES}
    try:
        with tempfile.TemporaryDirectory(prefix="romarr-artifact-read-") as directory:
            destination = Path(directory) / "candidate.zip"
            result = verify_current_candidate(
                expected,
                lambda: collect_candidate_artifact(
                    args.run_id, args.expected_head, expected,
                    lambda path: _authenticated_get(path, token),
                    lambda artifact_id, size: download_artifact(artifact_id, size, destination, token),
                    release_trial=args.release_trial,
                ),
            )
    except AcceptanceReceiptBlocked as error:
        parser.exit(1, "CANDIDATE ARTIFACT BLOCKED: " + str(error) + "\n")
    print(json.dumps(result, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
