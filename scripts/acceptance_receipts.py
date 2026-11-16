"""Validate fetched GitHub Actions run/job metadata without network or writes.

Inputs must come from separately authenticated GitHub API reads. Caller-supplied
dicts, including a PASS from this function, are NOT independently attested
evidence. Candidate Git tree, artifacts, scanners, protections and CodeRabbit
retain their own verification gates.
"""
import re

SHA = re.compile(r"^[0-9a-f]{40}$")
REPOSITORY = "TenchiMisaki/romarr-fork-sync"
WORKFLOW_PATH = ".github/workflows/merge-v2-policy.yml"
REQUIRED_JOBS = frozenset((
    "policy", "candidate", "docker-smoke", "windows-native",
    "Verify exact Git object transfer (read-only)",
))


class AcceptanceReceiptBlocked(ValueError):
    """Incomplete, inconsistent, or unauthenticated-to-source run claims."""


def validate_fetched_run_snapshot(run, jobs, expected_controller_sha, pr_number=1):
    """Check a completed review-ready run and exact jobs; perform no API calls."""
    if not isinstance(run, dict) or not isinstance(jobs, list):
        raise AcceptanceReceiptBlocked("Missing run or job records")
    if not isinstance(expected_controller_sha, str) or not SHA.fullmatch(expected_controller_sha):
        raise AcceptanceReceiptBlocked("Invalid expected controller commit")
    if type(pr_number) is not int or pr_number < 1:
        raise AcceptanceReceiptBlocked("Invalid expected PR number")
    run_id = run.get("id")
    attempt = run.get("run_attempt")
    if type(run_id) is not int or run_id < 1 or type(attempt) is not int or attempt < 1:
        raise AcceptanceReceiptBlocked("Missing exact run/attempt identity")
    if (run.get("repository", {}).get("full_name")
            if isinstance(run.get("repository"), dict) else None) != REPOSITORY:
        raise AcceptanceReceiptBlocked("Unexpected repository")
    if (run.get("head_repository", {}).get("full_name")
            if isinstance(run.get("head_repository"), dict) else None) != REPOSITORY:
        raise AcceptanceReceiptBlocked("Unexpected head repository")
    if run.get("path") != WORKFLOW_PATH or run.get("event") != "pull_request":
        raise AcceptanceReceiptBlocked("Wrong workflow/event")
    if run.get("head_sha") != expected_controller_sha:
        raise AcceptanceReceiptBlocked("Stale or incorrect controller head")
    if run.get("status") != "completed" or run.get("conclusion") != "success":
        raise AcceptanceReceiptBlocked("Workflow has not succeeded")
    prs = run.get("pull_requests")
    if not isinstance(prs, list) or len(prs) != 1:
        raise AcceptanceReceiptBlocked("Missing or ambiguous PR binding")
    pr = prs[0]
    if not isinstance(pr, dict) or pr.get("number") != pr_number:
        raise AcceptanceReceiptBlocked("Wrong PR number")
    if not isinstance(pr.get("head"), dict) or pr["head"].get("sha") != expected_controller_sha:
        raise AcceptanceReceiptBlocked("PR head does not match workflow head")
    if not isinstance(pr.get("base"), dict) or not isinstance(pr["base"].get("sha"), str) or not SHA.fullmatch(pr["base"]["sha"]):
        raise AcceptanceReceiptBlocked("Missing exact PR base commit")
    observed = set()
    job_ids = set()
    for job in jobs:
        if not isinstance(job, dict):
            raise AcceptanceReceiptBlocked("Malformed job record")
        name = job.get("name")
        job_id = job.get("id")
        if name not in REQUIRED_JOBS or name in observed:
            raise AcceptanceReceiptBlocked("Unexpected or duplicate job")
        if type(job_id) is not int or job_id < 1 or job_id in job_ids:
            raise AcceptanceReceiptBlocked("Missing or duplicate job ID")
        if job.get("run_id") != run_id:
            raise AcceptanceReceiptBlocked("Job belongs to a different run")
        if job.get("run_attempt") != attempt:
            raise AcceptanceReceiptBlocked("Job belongs to a different run attempt")
        if job.get("head_sha") != expected_controller_sha:
            raise AcceptanceReceiptBlocked("Job belongs to a different controller head")
        expected_run_url = f"https://api.github.com/repos/{REPOSITORY}/actions/runs/{run_id}"
        if job.get("run_url") != expected_run_url:
            raise AcceptanceReceiptBlocked("Job run URL identity mismatch")
        expected_check_url = f"https://api.github.com/repos/{REPOSITORY}/check-runs/{job_id}"
        if job.get("check_run_url") != expected_check_url:
            raise AcceptanceReceiptBlocked("Job check-run URL identity mismatch")
        if job.get("status") != "completed" or job.get("conclusion") != "success":
            raise AcceptanceReceiptBlocked("Failed, pending or skipped required job")
        steps = job.get("steps")
        if not isinstance(steps, list) or not steps:
            raise AcceptanceReceiptBlocked("Missing job-step evidence")
        for step in steps:
            if not isinstance(step, dict) or not isinstance(step.get("name"), str):
                raise AcceptanceReceiptBlocked("Malformed job step")
            if step.get("status") != "completed" or step.get("conclusion") != "success":
                raise AcceptanceReceiptBlocked("Failed, pending or skipped job step")
        observed.add(name)
        job_ids.add(job_id)
    if observed != REQUIRED_JOBS:
        raise AcceptanceReceiptBlocked("Required full-acceptance jobs missing")
    return {
        "run_id": run_id,
        "run_attempt": attempt,
        "controller_sha": expected_controller_sha,
        "pr_number": pr_number,
        "job_count": len(observed),
        "metadata_consistent": True,
        "write_performed": False,
        "candidate_and_artifacts_independently_verified": False,
    }
