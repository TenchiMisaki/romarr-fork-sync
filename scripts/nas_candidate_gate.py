"""Bind NAS and Compose checks to a scanned candidate and reviewed carrier."""

from scripts.windows_candidate_gate import _git, verify_or_start_candidate
from scripts.windows_candidate_receipt import SHA, WindowsCandidateBlocked, _matches_integer, _named_items, _repo_matches

BASE = "8c00f36ea22ba5e2479954f5bd410fb9600a4f55"
TREE = "c86e1fda6f8e1341e5c823a45ecb42d69f4287f6"
WORKFLOW = "nas-candidate.yml"
WORKFLOW_ID = 433328415
PREFIX = "romarr-nas-candidate"
PACKAGING = tuple(f"packaging/{name}/" for name in (
    "synology", "qnap", "asustor", "terramaster", "ugreen", "openmediavault",
))
WORKFLOW_PATHS = {".github/workflows/nas-packages.yml", ".github/workflows/nas-candidate.yml"}
STEPS = {
    "Verify NAS candidate carrier": ("Verify carrier and candidate",),
    "NAS packaging jobs / compose templates": (
        "Verify exact candidate checkout",
        "docker compose config, and a missing library refuses to start",
    ),
    "NAS packaging jobs / Synology SPK (spksrc)": (
        "Verify exact candidate checkout", "Build with spksrc",
        "Install, start, upgrade and remove it the way DSM does",
    ),
    "NAS packaging jobs / QNAP QPKG (QDK)": (
        "Verify exact candidate checkout", "Build with QDK", "Run it the way QTS does",
    ),
    "NAS packaging jobs / Asustor APK (apkg-tools)": (
        "Verify exact candidate checkout", "Build with apkg-tools", "Install and run it the way ADM does",
    ),
}


def packaging_changed(repo, work, receipt):
    paths = _git(repo, work, "diff", "--no-renames", "--name-only", "-z",
                 receipt["fork_sha"], receipt["candidate_sha"], "--").split("\0")
    return any(path in WORKFLOW_PATHS or path.startswith(PACKAGING) for path in paths)


def verify_nas_run(run, job_page, *, run_id, run_attempt, workflow_sha, candidate_sha, carrier_sha):
    if (
        any(not isinstance(sha, str) or not SHA.fullmatch(sha)
            for sha in (workflow_sha, candidate_sha, carrier_sha))
        or not isinstance(run, dict)
        or not _matches_integer(run.get("id"), run_id)
        or not _matches_integer(run.get("run_attempt"), run_attempt)
        or not _matches_integer(run.get("workflow_id"), WORKFLOW_ID)
        or run.get("path") != ".github/workflows/" + WORKFLOW
        or run.get("event") != "push"
        or run.get("head_branch") != f"{PREFIX}/{candidate_sha}"
        or run.get("head_sha") != carrier_sha
        or not _repo_matches(run.get("repository"))
        or not _repo_matches(run.get("head_repository"))
        or run.get("status") != "completed"
        or run.get("conclusion") != "success"
    ):
        raise WindowsCandidateBlocked("NAS candidate run is incomplete, failed, or mismatched")
    if not isinstance(job_page, dict):
        raise WindowsCandidateBlocked("Missing NAS candidate job response")
    jobs = _named_items(job_page.get("jobs"), "NAS job")
    if not _matches_integer(job_page.get("total_count"), len(jobs)) or set(jobs) != set(STEPS):
        raise WindowsCandidateBlocked("NAS candidate jobs are missing or unexpected")
    for name, job in jobs.items():
        if (
            not _matches_integer(job.get("run_id"), run_id)
            or not _matches_integer(job.get("run_attempt"), run_attempt)
            or job.get("head_sha") != carrier_sha
            or job.get("status") != "completed"
            or job.get("conclusion") != "success"
            or job.get("labels") != ["ubuntu-latest"]
        ):
            raise WindowsCandidateBlocked(f"Invalid NAS candidate job: {name}")
        steps = _named_items(job.get("steps"), "NAS step")
        for step in STEPS[name]:
            if steps.get(step, {}).get("conclusion") != "success":
                raise WindowsCandidateBlocked(f"Required NAS check did not pass: {step}")
        if any("upload-artifact@" in step and value.get("conclusion") != "skipped" for step, value in steps.items()):
            raise WindowsCandidateBlocked("NAS candidate published an unexpected package artifact")
    return {"run_id": run_id, "run_attempt": run_attempt, "candidate_sha": candidate_sha}


def verify_or_start_nas(work, repo, receipt, state, ssh):
    return verify_or_start_candidate(
        work, repo, receipt, state, ssh, workflow_base=BASE, workflows_tree=TREE,
        workflow=WORKFLOW, prefix=PREFIX, label="NAS", verify=verify_nas_run,
    )
