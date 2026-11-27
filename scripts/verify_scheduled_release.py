"""Verify a scheduled release candidate with read-only GitHub credentials."""
import hashlib
import json
import os
from pathlib import Path
import tempfile
import urllib.request
import zipfile

from scripts.acceptance_receipts import AcceptanceReceiptBlocked, REPOSITORY, SHA, WORKFLOW_PATH
from scripts.branch_rules_readback import BranchRulesBlocked, inspect_effective_main_rules
from scripts.candidate_artifact_evidence import EXACT_IDENTITIES, _artifact_metadata, collect_candidate_artifact
from scripts.read_acceptance_receipt import _authenticated_get, _read_github_json, _read_run_and_jobs
from scripts.read_candidate_artifact import PUBLIC_SOURCES, download_artifact, verify_git_and_rest_candidate

MARKER_FILE = "release-candidate-identity.json"
MARKER_LIMIT = 16 * 1024


def read_destination_rules(fork_sha, read_request=_read_github_json):
    """Check the destination's public policy without sending the private Actions token."""
    root = PUBLIC_SOURCES["fork_sha"]
    headers = {"Accept": "application/vnd.github+json", "Cache-Control": "no-cache"}
    repo = read_request(urllib.request.Request(root, headers=headers))
    branch = read_request(urllib.request.Request(root + "/branches/main", headers=headers))
    rules = read_request(urllib.request.Request(root + "/rules/branches/main?per_page=100", headers=headers), list)
    return inspect_effective_main_rules(repo, branch, rules, fork_sha)


def _read_identity(path, size, digest, run_id, controller_sha):
    try:
        with Path(path).open("rb") as stream:
            raw = stream.read(MARKER_LIMIT + 1)
        if len(raw) != size or "sha256:" + hashlib.sha256(raw).hexdigest() != digest:
            raise AcceptanceReceiptBlocked("Scheduled identity archive size or digest mismatch")
        with zipfile.ZipFile(path) as archive:
            members = archive.infolist()
            if len(members) != 1 or members[0].filename != MARKER_FILE or not 0 < members[0].file_size <= 4096:
                raise AcceptanceReceiptBlocked("Invalid scheduled identity archive layout")
            identity = json.loads(archive.read(members[0]))
    except (OSError, ValueError, zipfile.BadZipFile, RuntimeError) as error:
        if isinstance(error, AcceptanceReceiptBlocked):
            raise
        raise AcceptanceReceiptBlocked("Could not read scheduled identity archive") from None
    binding = {"run_id": run_id, "attempt": 1, "controller_sha": controller_sha}
    if (not isinstance(identity, dict) or set(identity) != set(EXACT_IDENTITIES) | binding.keys()
            or any(identity.get(key) != value for key, value in binding.items())
            or any(not isinstance(identity[key], str) or not SHA.fullmatch(identity[key]) for key in EXACT_IDENTITIES)):
        raise AcceptanceReceiptBlocked("Identity does not match the scheduled run or required Git objects")
    return {key: identity[key] for key in EXACT_IDENTITIES}


def verify_scheduled_release(run_id, controller_sha, read_json, read_archive, check_current=verify_git_and_rest_candidate):
    if not isinstance(controller_sha, str) or not SHA.fullmatch(controller_sha):
        raise AcceptanceReceiptBlocked("Missing trusted ForkSync controller SHA")
    run, jobs = _read_run_and_jobs(run_id, read_json)
    if (run.get("event") != "schedule" or run.get("head_branch") != "main"
            or run.get("head_sha") != controller_sha or run.get("path") != WORKFLOW_PATH
            or run.get("status") != "completed" or run.get("conclusion") != "success"
            or run.get("run_attempt") != 1):
        raise AcceptanceReceiptBlocked("Run is outside the trusted first-attempt scheduled scope")
    candidate = [job for job in jobs if isinstance(job, dict) and job.get("name") == "candidate"]
    if len(candidate) == 1 and candidate[0].get("conclusion") == "skipped":
        return {"run_id": run_id, "candidate_status": "SKIPPED", "publisher_authorized": False, "write_performed": False}

    run_path = f"/actions/runs/{run_id}"
    artifact_id, size, digest = _artifact_metadata(
        run, read_json(f"{run_path}/artifacts?per_page=100"),
        name="romarr-release-identity-1", limit=MARKER_LIMIT,
    )
    expected = _read_identity(read_archive(artifact_id, size), size, digest, run_id, controller_sha)
    return check_current(expected, lambda: collect_candidate_artifact(
        run_id, controller_sha, expected, read_json, read_archive, release_trial=True,
    ))


def main():
    run_id = os.environ.get("FORKSYNC_SOURCE_RUN", "")
    if os.environ.get("GITHUB_REPOSITORY") != REPOSITORY or not run_id.isascii() or not run_id.isdecimal():
        raise SystemExit("BLOCKED: unexpected workflow repository or run identity")
    token = os.environ.get("ROMARR_ACTIONS_READ_TOKEN", "")
    try:
        with tempfile.TemporaryDirectory(prefix="romarr-release-evidence-") as directory:
            result = verify_scheduled_release(
                int(run_id), os.environ.get("GITHUB_SHA", ""),
                lambda path: _authenticated_get(path, token),
                lambda artifact_id, size: download_artifact(
                    artifact_id, size, Path(directory) / f"{artifact_id}.zip", token,
                ),
            )
            if result.get("release_version_only_eligible") is True:
                result.update(read_destination_rules(result["fork_sha"]))
    except (AcceptanceReceiptBlocked, BranchRulesBlocked) as error:
        raise SystemExit("BLOCKED: " + str(error)) from None
    print(json.dumps(result, sort_keys=True))


if __name__ == "__main__":
    main()
