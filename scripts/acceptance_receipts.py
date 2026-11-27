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
CANDIDATE_JOB_STEPS = {
    "scheduled-source-check": (
        "Compare current public source heads (read-only)",
        "Decide whether a full acceptance pass is required",
    ),
    "policy": ("Validate v2 classification without network or writes",),
    "candidate": (
        "Pin prepared candidate identity before untrusted source execution",
        "Scan candidate tree and classify exact known public test vectors",
        "Scan all newly reachable historical Git blobs including deleted files",
        "Run candidate Python tests without controller checkout or credentials",
        "Recheck exact tested tree and package read-only source",
        "Upload verified source only after scanner and tests passed",
    ),
    "docker-smoke": (
        "Verify archive digest and extract without traversal",
        "Build both images and run real loopback/authorization smoke tests",
    ),
    "windows-native": (
        "Verify archive digest and extract without traversal",
        "Build native self-contained Windows package (no release publication)",
        "Execute actual native ROMarr EXE smoke proof",
    ),
}
TRANSFER_STEPS = {
    "schedule": (
        "Record exact successful scheduled validation",
        "Verify exact Git object transfer before recording the marker",
        "Verify tested candidate matches the freshly compared public refs",
    ),
    "workflow_dispatch": (
        "Verify exact Git object transfer (read-only)",
        "Independently verify exact tested commit without checkout or push",
    ),
}


class AcceptanceReceiptBlocked(ValueError):
    """Incomplete, inconsistent, or unauthenticated-to-source run claims."""


def _repository_name(record):
    return record.get("full_name") if isinstance(record, dict) else None


def _passed(record):
    return record.get("status") == "completed" and record.get("conclusion") == "success"


def _verify_job_identity(job, run_id, attempt, expected_controller_sha):
    job_id = job.get("id")
    if type(job_id) is not int or job_id < 1:
        raise AcceptanceReceiptBlocked("Missing or duplicate job ID")
    if job.get("run_id") != run_id:
        raise AcceptanceReceiptBlocked("Job belongs to a different run")
    if job.get("run_attempt") != attempt:
        raise AcceptanceReceiptBlocked("Job belongs to a different run attempt")
    if job.get("head_sha") != expected_controller_sha:
        raise AcceptanceReceiptBlocked("Job belongs to a different controller head")
    root = f"https://api.github.com/repos/{REPOSITORY}"
    if job.get("run_url") != f"{root}/actions/runs/{run_id}":
        raise AcceptanceReceiptBlocked("Job run URL identity mismatch")
    if job.get("check_run_url") != f"{root}/check-runs/{job_id}":
        raise AcceptanceReceiptBlocked("Job check-run URL identity mismatch")
    return job_id


def validate_main_candidate_run(run, jobs, expected_controller_sha):
    """Require actual source, scan, test and transfer jobs on a trusted main run."""
    if not isinstance(run, dict) or not isinstance(jobs, list):
        raise AcceptanceReceiptBlocked("Missing run or job records")
    if not isinstance(expected_controller_sha, str) or not SHA.fullmatch(expected_controller_sha):
        raise AcceptanceReceiptBlocked("Invalid expected controller commit")
    run_id = run.get("id")
    attempt = run.get("run_attempt")
    if type(run_id) is not int or run_id < 1 or type(attempt) is not int or attempt < 1:
        raise AcceptanceReceiptBlocked("Missing exact run/attempt identity")
    if any(_repository_name(run.get(field)) != REPOSITORY for field in ("repository", "head_repository")):
        raise AcceptanceReceiptBlocked("Unexpected run repository identity")
    event = run.get("event")
    if (event not in ("schedule", "workflow_dispatch") or run.get("path") != WORKFLOW_PATH
            or run.get("head_branch") != "main" or run.get("head_sha") != expected_controller_sha):
        raise AcceptanceReceiptBlocked("Wrong workflow, event, branch or controller head")
    if not _passed(run):
        raise AcceptanceReceiptBlocked("Workflow has not succeeded")

    transfer_job, *transfer_steps = TRANSFER_STEPS[event]
    required = {**CANDIDATE_JOB_STEPS, transfer_job: transfer_steps}
    alternate_job = TRANSFER_STEPS["schedule" if event == "workflow_dispatch" else "workflow_dispatch"][0]
    observed = set()
    job_ids = set()
    for job in jobs:
        if not isinstance(job, dict) or not isinstance(job.get("name"), str):
            raise AcceptanceReceiptBlocked("Malformed job record")
        name = job["name"]
        if name in observed or (name not in required and name != alternate_job):
            raise AcceptanceReceiptBlocked("Unexpected or duplicate job")
        job_id = _verify_job_identity(job, run_id, attempt, expected_controller_sha)
        if job_id in job_ids:
            raise AcceptanceReceiptBlocked("Missing or duplicate job ID")
        observed.add(name)
        job_ids.add(job_id)
        if name == alternate_job:
            if job.get("status") != "completed" or job.get("conclusion") != "skipped":
                raise AcceptanceReceiptBlocked("Unexpected object transfer path ran")
            continue
        if not _passed(job):
            raise AcceptanceReceiptBlocked("Required candidate job did not pass: " + name)
        steps = job.get("steps")
        if not isinstance(steps, list):
            raise AcceptanceReceiptBlocked("Missing job-step evidence: " + name)
        for step_name in required[name]:
            matching = [step for step in steps if isinstance(step, dict) and step.get("name") == step_name]
            if len(matching) != 1 or not _passed(matching[0]):
                raise AcceptanceReceiptBlocked("Required candidate step did not pass: " + step_name)
    if not required.keys() <= observed:
        raise AcceptanceReceiptBlocked("Required candidate jobs missing")
    return {
        "run_id": run_id,
        "run_attempt": attempt,
        "controller_sha": expected_controller_sha,
        "event": event,
        "validated_job_count": len(required),
        "metadata_consistent": True,
        "candidate_and_artifacts_independently_verified": False,
        "publisher_authorized": False,
        "write_performed": False,
    }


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
        if name not in REQUIRED_JOBS or name in observed:
            raise AcceptanceReceiptBlocked("Unexpected or duplicate job")
        job_id = _verify_job_identity(job, run_id, attempt, expected_controller_sha)
        if job_id in job_ids:
            raise AcceptanceReceiptBlocked("Missing or duplicate job ID")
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
