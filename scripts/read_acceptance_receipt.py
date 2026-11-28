"""Read-only, bounded GitHub API intake for an exact staging acceptance run.

This is NOT a trusted publisher or an artifact/content attestation. Its output
establishes metadata consistency only, and depends on independently authenticated
API responses. No API credentials are printed, stored, or forwarded on redirects.
"""
import argparse
import json
import os
import urllib.error
import urllib.request

from scripts.acceptance_receipts import (
    AcceptanceReceiptBlocked, REPOSITORY, validate_fetched_run_snapshot,
    validate_main_candidate_run,
)

from scripts.vm_public_api import authenticate_public_read

ROOT = f"https://api.github.com/repos/{REPOSITORY}"
MAX_RESPONSE_BYTES = 2_000_000


class _RejectRedirects(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        raise AcceptanceReceiptBlocked("Unexpected GitHub API redirect")


def _github_get_request(path, token):
    if not isinstance(token, str) or not token.strip():
        raise AcceptanceReceiptBlocked("Missing read-only API authentication")
    if not isinstance(path, str) or not path.startswith("/") or ".." in path:
        raise AcceptanceReceiptBlocked("Invalid GitHub API path")
    return urllib.request.Request(
        ROOT + path,
        headers={
            "Accept": "application/vnd.github+json",
            "Authorization": "Bearer " + token,
            "X-GitHub-Api-Version": "2022-11-28",
        },
        method="GET",
    )


def _authenticated_get(path, token):
    """Bounded GET against a fixed GitHub API host; fail closed on redirects."""
    return _read_github_json(_github_get_request(path, token))


def _read_github_json(req, expected_type=dict):
    req = authenticate_public_read(req)
    opener = urllib.request.build_opener(_RejectRedirects())
    try:
        with opener.open(req, timeout=20) as response:
            if response.status != 200 or response.geturl() != req.full_url:
                raise AcceptanceReceiptBlocked("GitHub API response identity or status mismatch")
            raw = response.read(MAX_RESPONSE_BYTES + 1)
            if len(raw) > MAX_RESPONSE_BYTES:
                raise AcceptanceReceiptBlocked("GitHub API response too large")
    except (urllib.error.HTTPError, urllib.error.URLError, TimeoutError) as exc:
        # Never echo a URL, Authorization header, or response body to CI logs.
        raise AcceptanceReceiptBlocked("GitHub API read failed") from None
    try:
        result = json.loads(raw)
    except (ValueError, UnicodeError):
        raise AcceptanceReceiptBlocked("GitHub API response is invalid JSON") from None
    if not isinstance(result, expected_type):
        raise AcceptanceReceiptBlocked("Unexpected GitHub API response shape")
    return result


def _read_run_and_jobs(run_id, read_json):
    if type(run_id) is not int or run_id < 1:
        raise AcceptanceReceiptBlocked("Invalid requested run ID")
    if read_json is None:
        raise AcceptanceReceiptBlocked("Authenticated reader not provided")
    run = read_json(f"/actions/runs/{run_id}")
    if not isinstance(run, dict) or run.get("id") != run_id:
        raise AcceptanceReceiptBlocked("GitHub run record does not match requested run")
    attempt = run.get("run_attempt")
    if type(attempt) is not int or attempt < 1:
        raise AcceptanceReceiptBlocked("Missing exact run attempt")
    envelope = read_json(f"/actions/runs/{run_id}/attempts/{attempt}/jobs?per_page=100")
    if not isinstance(envelope, dict) or type(envelope.get("total_count")) is not int:
        raise AcceptanceReceiptBlocked("Missing attempt-specific job count")
    jobs = envelope.get("jobs")
    if (not isinstance(jobs, list)
            or envelope["total_count"] > 100
            or envelope["total_count"] != len(jobs)):
        raise AcceptanceReceiptBlocked("Job pagination or inventory incomplete")
    return run, jobs


def collect_main_candidate_run(run_id, expected_sha, read_json=None):
    """Read the current GitHub run and confirm its required jobs actually ran."""
    run, jobs = _read_run_and_jobs(run_id, read_json)
    result = validate_main_candidate_run(run, jobs, expected_sha)
    if read_json(f"/actions/runs/{run_id}") != run:
        raise AcceptanceReceiptBlocked("Run changed while collecting candidate metadata")
    return result


def collect_run_consistency(run_id, expected_sha, pr_number=1, read_json=None):
    """Fetch current PR and attempt-specific job metadata; never issue writes."""
    if type(pr_number) is not int or pr_number < 1:
        raise AcceptanceReceiptBlocked("Invalid requested PR number")
    run, jobs = _read_run_and_jobs(run_id, read_json)
    pr = read_json(f"/pulls/{pr_number}")
    if not isinstance(pr, dict):
        raise AcceptanceReceiptBlocked("Missing live pull request")
    head = pr.get("head")
    base = pr.get("base")
    if (pr.get("number") != pr_number
            or pr.get("state") != "open"
            or pr.get("merged") is not False
            or not isinstance(head, dict)
            or not isinstance(base, dict)
            or head.get("sha") != expected_sha
            or head.get("ref") != "feat/validated-upstream-merge-v2"
            or not isinstance(head.get("repo"), dict)
            or head["repo"].get("full_name") != REPOSITORY
            or base.get("ref") != "main"
            or not isinstance(base.get("repo"), dict)
            or base["repo"].get("full_name") != REPOSITORY):
        raise AcceptanceReceiptBlocked("Live PR identity/head/base changed")
    validated = validate_fetched_run_snapshot(run, jobs, expected_sha, pr_number)
    return {
        **validated,
        "live_pr_identity_consistent": True,
        "job_inventory_complete_for_attempt": True,
        "independent_source_artifact_review": "NOT VERIFIED",
        "coderabbit_review": "NOT VERIFIED",
        "publisher_authorized": False,
    }


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--run-id", type=int, required=True)
    parser.add_argument("--expected-head", required=True)
    parser.add_argument("--main-candidate", action="store_true",
                        help="Check a scheduled or manually dispatched candidate on ForkSync main")
    args = parser.parse_args(argv)
    token = os.environ.get("ROMARR_ACTIONS_READ_TOKEN", "")
    try:
        collector = collect_main_candidate_run if args.main_candidate else collect_run_consistency
        result = collector(
            args.run_id,
            args.expected_head,
            read_json=lambda path: _authenticated_get(path, token),
        )
    except AcceptanceReceiptBlocked as exc:
        parser.exit(1, "ACCEPTANCE METADATA: BLOCKED - " + str(exc) + "\n")
    print(json.dumps(result, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
