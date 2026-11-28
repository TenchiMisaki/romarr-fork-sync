"""Validate GitHub metadata for an explicitly dispatched Windows candidate run."""

import re


REPOSITORY = "TenchiMisaki/romarr"
WORKFLOW_PATH = ".github/workflows/windows.yml"
WORKFLOW_ID = 411590946
SHA = re.compile(r"[0-9a-f]{40}")
CHECKOUT = "Verify exact candidate checkout"
DESKTOP = "Native desktop package and EXE proof"
RELEASE = "Attach tested desktop packages to release"
INSTALLER_UPLOAD = "Upload desktop ZIP and unsigned MSIX"
SMOKE_STEPS = (
    CHECKOUT,
    "Prove loopback health, authentication and persisted settings",
    "Test file reports without writing antivirus fixtures",
)
REQUIRED_STEPS = {
    "source-smoke (3.11)": SMOKE_STEPS,
    "source-smoke (3.13)": SMOKE_STEPS,
    DESKTOP: (
        CHECKOUT,
        "Build self-contained ZIP and unsigned MSIX",
        "Run the real native EXE with no external Python or Git",
        "Upload native proof and logs",
    ),
}


class WindowsCandidateBlocked(ValueError):
    """The bound Windows result does not authorize publication."""


def _positive_int(value):
    return type(value) is int and value > 0


def _matches_integer(actual, expected):
    return type(actual) is int and actual == expected


def _repo_matches(metadata):
    return isinstance(metadata, dict) and metadata.get("full_name") == REPOSITORY


def _named_items(items, label):
    if not isinstance(items, list):
        raise WindowsCandidateBlocked(f"Missing Windows {label} inventory")
    found = {}
    for item in items:
        name = item.get("name") if isinstance(item, dict) else None
        if not isinstance(name, str) or not name or name in found:
            raise WindowsCandidateBlocked(f"Invalid or duplicate Windows {label}")
        found[name] = item
    return found


def verify_windows_candidate(run, job_page, *, run_id, run_attempt, workflow_sha, candidate_sha):
    """Accept only complete results bound to a trusted dispatch record.

    Read run and attempt-specific job metadata directly from GitHub. Supply the
    expected identifiers from the local dispatch record, not from this response.
    The workflow's checked-out candidate differs from the run's main-branch SHA.
    """
    if (
        not _positive_int(run_id)
        or not _positive_int(run_attempt)
        or not isinstance(workflow_sha, str)
        or not SHA.fullmatch(workflow_sha)
        or not isinstance(candidate_sha, str)
        or not SHA.fullmatch(candidate_sha)
    ):
        raise WindowsCandidateBlocked("Invalid expected Windows dispatch identity")
    if not isinstance(run, dict) or (
        not _matches_integer(run.get("id"), run_id)
        or not _matches_integer(run.get("run_attempt"), run_attempt)
        or not _matches_integer(run.get("workflow_id"), WORKFLOW_ID)
        or run.get("path") != WORKFLOW_PATH
        or run.get("event") != "workflow_dispatch"
        or run.get("head_branch") != "main"
        or run.get("head_sha") != workflow_sha
        or run.get("display_title") != f"Windows candidate {candidate_sha}"
        or not _repo_matches(run.get("repository"))
        or not _repo_matches(run.get("head_repository"))
    ):
        raise WindowsCandidateBlocked("Windows run does not match the trusted dispatch")
    if run.get("status") != "completed" or run.get("conclusion") != "success":
        raise WindowsCandidateBlocked("Windows candidate run has not succeeded")
    if not isinstance(job_page, dict):
        raise WindowsCandidateBlocked("Missing Windows job response")
    jobs = _named_items(job_page.get("jobs"), "job")
    expected = set(REQUIRED_STEPS)
    if not _matches_integer(job_page.get("total_count"), len(jobs)) or set(jobs) not in (
        expected, expected | {RELEASE}
    ):
        raise WindowsCandidateBlocked("Windows jobs are missing or unexpected")

    for name, job in jobs.items():
        if (
            not _matches_integer(job.get("run_id"), run_id)
            or not _matches_integer(job.get("run_attempt"), run_attempt)
            or job.get("head_sha") != workflow_sha
            or job.get("status") != "completed"
            or job.get("conclusion") != ("skipped" if name == RELEASE else "success")
        ):
            raise WindowsCandidateBlocked(f"Invalid Windows result for {name}")
        if name == RELEASE:
            continue
        if job.get("labels") != ["windows-latest"]:
            raise WindowsCandidateBlocked(f"Unexpected runner for {name}")
        steps = _named_items(job.get("steps"), "step")
        for step_name in REQUIRED_STEPS[name]:
            step = steps.get(step_name, {})
            if step.get("status") != "completed" or step.get("conclusion") != "success":
                raise WindowsCandidateBlocked(f"Required step did not pass in {name}: {step_name}")
        if name == DESKTOP and steps.get(INSTALLER_UPLOAD, {}).get("conclusion") != "skipped":
            raise WindowsCandidateBlocked("Candidate run did not skip the installer upload")
    return {"run_id": run_id, "run_attempt": run_attempt,
            "workflow_sha": workflow_sha, "candidate_sha": candidate_sha}
