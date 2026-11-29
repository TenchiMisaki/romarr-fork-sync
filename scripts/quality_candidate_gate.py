"""Verify the required hosted quality jobs for a ROMarr merge candidate."""

from functools import partial

from scripts.windows_candidate_gate import _git, verify_or_start_candidate
from scripts.windows_candidate_receipt import (
    SHA, WindowsCandidateBlocked, _matches_integer, _named_items, _repo_matches,
)


WORKFLOW = "fork-sync-quality-candidate.yml"
PREFIX = "romarr-quality-candidate"
ROUTER_PATH = ".github/fork-sync/candidate_validation_routes.py"
JOBS = {
    "Verify candidate and select required checks": ("Verify exact identities and select checks",),
    "Hosted Linux regression": (
        "Verify exact candidate checkout",
        "Install candidate dependencies on the hosted runner",
        "Run Linux regression and verify required coverage",
    ),
    "Android candidate / android": (
        "Verify exact candidate checkout", "Build APKs and release bundle",
        "Run Android instrumentation tests",
    ),
    "Root Compose candidate / compose-library": (
        "Verify exact candidate checkout", "Build the standard image",
        "Check startup with and without the library directory",
    ),
    "Packaging manifest validation": ("Verify checkout and validate changed packaging targets",),
}


def required_quality_jobs(routes):
    required = {"Verify candidate and select required checks"}
    if routes.linux == "hosted":
        required.add("Hosted Linux regression")
    if routes.android:
        required.add("Android candidate / android")
    if routes.compose:
        required.add("Root Compose candidate / compose-library")
    if routes.packaging:
        required.add("Packaging manifest validation")
    return required


def verify_quality_run(run, job_page, *, run_id, run_attempt, workflow_id,
                       workflow_sha, candidate_sha, carrier_sha, required):
    if (
        any(not isinstance(sha, str) or not SHA.fullmatch(sha)
            for sha in (workflow_sha, candidate_sha, carrier_sha))
        or not isinstance(run, dict)
        or not _matches_integer(run.get("id"), run_id)
        or not _matches_integer(run.get("run_attempt"), run_attempt)
        or not _matches_integer(run.get("workflow_id"), workflow_id)
        or run.get("path") != ".github/workflows/" + WORKFLOW
        or run.get("event") != "push"
        or run.get("head_branch") != f"{PREFIX}/{candidate_sha}"
        or run.get("head_sha") != carrier_sha
        or not _repo_matches(run.get("repository"))
        or not _repo_matches(run.get("head_repository"))
        or run.get("status") != "completed"
        or run.get("conclusion") != "success"
    ):
        raise WindowsCandidateBlocked("Hosted quality run is incomplete, failed, or mismatched")
    if not isinstance(job_page, dict) or not required <= JOBS.keys():
        raise WindowsCandidateBlocked("Missing or invalid hosted quality job response")
    jobs = _named_items(job_page.get("jobs"), "hosted quality job")
    if not _matches_integer(job_page.get("total_count"), len(jobs)) or not required <= jobs.keys():
        raise WindowsCandidateBlocked("Required hosted quality jobs are missing")
    for name in sorted(required):
        job = jobs[name]
        runner = "ubuntu-latest" if name == "Root Compose candidate / compose-library" else "ubuntu-24.04"
        if (
            not _matches_integer(job.get("run_id"), run_id)
            or not _matches_integer(job.get("run_attempt"), run_attempt)
            or job.get("head_sha") != carrier_sha
            or job.get("status") != "completed"
            or job.get("conclusion") != "success"
            or job.get("labels") != [runner]
        ):
            raise WindowsCandidateBlocked(f"Invalid hosted quality job: {name}")
        steps = job.get("steps")
        if not isinstance(steps, list) or any(
            not isinstance(step, dict) or not isinstance(step.get("name"), str)
            or not step["name"] for step in steps
        ):
            raise WindowsCandidateBlocked(f"Invalid hosted quality steps: {name}")
        for step in JOBS[name]:
            matching = [item for item in steps if item["name"] == step]
            if len(matching) != 1 or matching[0].get("conclusion") != "success":
                raise WindowsCandidateBlocked(f"Required hosted quality check did not pass: {step}")
    return {"run_id": run_id, "run_attempt": run_attempt, "candidate_sha": candidate_sha}


def verify_or_start_quality(work, repo, receipt, state, ssh, *, pin, routes, local_router):
    workflow_base, workflows_tree, workflow_id = pin
    public_router = _git(repo, work, "show", f"{workflow_base}:{ROUTER_PATH}")
    if public_router != local_router.read_text(encoding="utf-8").strip():
        raise WindowsCandidateBlocked("The hosted and publisher routing policies differ")
    return verify_or_start_candidate(
        work, repo, receipt, state, ssh, workflow_base=workflow_base,
        workflows_tree=workflows_tree, workflow=WORKFLOW, prefix=PREFIX,
        label="Quality", verify=partial(
            verify_quality_run, workflow_id=workflow_id, required=required_quality_jobs(routes),
        ),
    )
