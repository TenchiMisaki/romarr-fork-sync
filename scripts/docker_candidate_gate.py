"""Require exact, pre-publication hosted Docker smoke tests for changed inputs."""

from functools import partial

from scripts.windows_candidate_gate import _git, verify_or_start_candidate
from scripts.windows_candidate_receipt import (
    SHA,
    WindowsCandidateBlocked,
    _matches_integer,
    _named_items,
    _repo_matches,
)

WORKFLOW = "docker-candidate.yml"
PREFIX = "romarr-docker-candidate"
BUILD_PATHS = (
    "Dockerfile", "Dockerfile.browser", "Dockerfile.dockerignore",
    "Dockerfile.browser.dockerignore", ".dockerignore", "requirements.txt", "docker/",
)
JOBS = {"Docker candidate smoke (standard)", "Docker candidate smoke (browser)"}
STEPS = (
    "Verify and export exact staged candidate",
    "Build exact candidate image",
    "Verify image readiness and authorization",
)


def docker_inputs_changed(repo, work, receipt):
    changes = _git(
        repo, work, "diff", "--no-renames", "--name-only", "-z",
        receipt["fork_sha"], receipt["candidate_sha"], "--", *BUILD_PATHS,
    )
    return bool(changes)


def verify_docker_run(run, job_page, *, run_id, run_attempt, workflow_id,
                      workflow_sha, candidate_sha, carrier_sha):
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
        raise WindowsCandidateBlocked("Docker candidate run is incomplete, failed, or mismatched")
    if not isinstance(job_page, dict):
        raise WindowsCandidateBlocked("Missing Docker candidate job response")
    jobs = _named_items(job_page.get("jobs"), "Docker job")
    if not _matches_integer(job_page.get("total_count"), len(jobs)) or set(jobs) != JOBS:
        raise WindowsCandidateBlocked("Docker candidate jobs are missing or unexpected")
    for name, job in jobs.items():
        if (
            not _matches_integer(job.get("run_id"), run_id)
            or not _matches_integer(job.get("run_attempt"), run_attempt)
            or job.get("head_sha") != carrier_sha
            or job.get("status") != "completed"
            or job.get("conclusion") != "success"
            or job.get("labels") != ["ubuntu-latest"]
        ):
            raise WindowsCandidateBlocked(f"Invalid Docker candidate job: {name}")
        steps = _named_items(job.get("steps"), "Docker step")
        for step in STEPS:
            if steps.get(step, {}).get("conclusion") != "success":
                raise WindowsCandidateBlocked(f"Required Docker check did not pass: {step}")
    return {"run_id": run_id, "run_attempt": run_attempt, "candidate_sha": candidate_sha}


def verify_or_start_docker(work, repo, receipt, state, ssh, *, pin):
    workflow_base, workflows_tree, workflow_id = pin
    return verify_or_start_candidate(
        work, repo, receipt, state, ssh, workflow_base=workflow_base,
        workflows_tree=workflows_tree, workflow=WORKFLOW, prefix=PREFIX,
        label="Docker", verify=partial(verify_docker_run, workflow_id=workflow_id),
    )
