"""Bind a private GitHub Actions archive to required jobs and an exact merge."""
import datetime as dt
from hashlib import sha256
from contextlib import contextmanager, ExitStack
import re
import shutil
import stat
import subprocess
import tempfile
import zipfile
from pathlib import Path

from scripts.acceptance_receipts import AcceptanceReceiptBlocked, REPOSITORY, SHA, WORKFLOW_PATH
from scripts.read_acceptance_receipt import collect_main_candidate_run
from scripts.release_trial import ReleaseTrialBlocked
from scripts.verified_git_bundle import MAX_SIZE, open_verified_bundle

ARTIFACT = "romarr-v2-verified-source"
RECEIPT = "romarr-v2-receipt.json"
BUNDLE = "romarr-v2-candidate.bundle"
SOURCE = "romarr-v2-source.tar"
MEMBER_LIMITS = {
    RECEIPT: 64 * 1024,
    BUNDLE: MAX_SIZE,
    SOURCE: 512 * 1024 * 1024,
    "romarr-v2-trusted/verify_candidate_artifact.py": 64 * 1024,
    "romarr-v2-trusted/verified_git_bundle.py": 64 * 1024,
}
ARCHIVE_LIMIT = sum(MEMBER_LIMITS.values()) + 1024 * 1024
EXACT_IDENTITIES = ("candidate_sha", "candidate_tree_sha", "fork_sha", "upstream_sha")


def _utc(value):
    if not isinstance(value, str) or not value.endswith("Z"):
        raise AcceptanceReceiptBlocked("Missing GitHub UTC artifact or run timestamp")
    try:
        return dt.datetime.fromisoformat(value[:-1] + "+00:00")
    except ValueError:
        raise AcceptanceReceiptBlocked("Malformed GitHub UTC artifact or run timestamp") from None


def _artifact_metadata(run, inventory, *, name=ARTIFACT, limit=ARCHIVE_LIMIT):
    if not isinstance(inventory, dict) or not isinstance(inventory.get("artifacts"), list):
        raise AcceptanceReceiptBlocked("Missing run artifact inventory")
    artifacts = inventory["artifacts"]
    if type(inventory.get("total_count")) is not int or inventory["total_count"] != len(artifacts):
        raise AcceptanceReceiptBlocked("Incomplete artifact inventory")
    matching = [a for a in artifacts if isinstance(a, dict) and a.get("name") == name]
    if len(matching) != 1:
        raise AcceptanceReceiptBlocked("Expected exactly one candidate artifact")
    item = matching[0]
    artifact_id = item.get("id")
    size = item.get("size_in_bytes")
    digest = item.get("digest")
    if (type(artifact_id) is not int or artifact_id < 1 or item.get("expired") is not False
            or type(size) is not int or not 1 <= size <= limit
            or not isinstance(digest, str) or not re.fullmatch(r"sha256:[0-9a-f]{64}", digest)):
        raise AcceptanceReceiptBlocked("Candidate artifact has invalid identity, size, digest or retention")
    if item.get("archive_download_url") != f"https://api.github.com/repos/{REPOSITORY}/actions/artifacts/{artifact_id}/zip":
        raise AcceptanceReceiptBlocked("Artifact download identity mismatch")
    origin = item.get("workflow_run")
    repository = run.get("repository")
    head_repository = run.get("head_repository")
    repository_id = repository.get("id") if isinstance(repository, dict) else None
    if (type(repository_id) is not int or repository_id < 1
            or repository.get("full_name") != REPOSITORY
            or not isinstance(head_repository, dict)
            or head_repository.get("id") != repository_id
            or head_repository.get("full_name") != REPOSITORY
            or not isinstance(origin, dict)
            or any(origin.get(field) != value for field, value in {
                "id": run["id"], "repository_id": repository_id, "head_repository_id": repository_id,
                "head_branch": "main", "head_sha": run["head_sha"],
            }.items())):
        raise AcceptanceReceiptBlocked("Artifact repository, run or controller head mismatch")
    if not _utc(run.get("run_started_at")) <= _utc(item.get("created_at")) <= _utc(run.get("updated_at")):
        raise AcceptanceReceiptBlocked("Artifact was created outside the verified run window")
    return artifact_id, size, digest


def _sha256(source):
    checksum = sha256()
    for block in iter(lambda: source.read(1024 * 1024), b""):
        checksum.update(block)
    return checksum.hexdigest()


def _inspect_archive(archive_path, size, digest, expected, release_trial):
    with open_verified_archive(archive_path, size, digest, expected, release_trial) as (_, receipt):
        if release_trial:
            return {key: receipt[key] for key in ("release_version_only_eligible", "release_version")}
        return {}


@contextmanager
def open_verified_archive(archive_path, size, digest, expected, release_trial):
    """Keep verified Git objects private and available without checking out candidate code."""
    with ExitStack() as stack:
        try:
            downloaded = stack.enter_context(Path(archive_path).open("rb"))
            temporary = stack.enter_context(tempfile.TemporaryDirectory(prefix="fork-sync-evidence-"))
            downloaded.seek(0, 2)
            if downloaded.tell() != size:
                raise AcceptanceReceiptBlocked("Downloaded ZIP differs from GitHub artifact size")
            downloaded.seek(0)
            if "sha256:" + _sha256(downloaded) != digest:
                raise AcceptanceReceiptBlocked("Downloaded ZIP differs from GitHub artifact digest")
            archive = stack.enter_context(zipfile.ZipFile(downloaded))
            bundle_path, receipt_path = _extract_git_members(archive, Path(temporary))
            repo, receipt = stack.enter_context(open_verified_bundle(bundle_path, receipt_path, expected, release_trial))
            with archive.open(SOURCE) as source:
                if _sha256(source) != receipt.get("archive_sha256"):
                    raise AcceptanceReceiptBlocked("Source archive digest differs from verified receipt")
        except AcceptanceReceiptBlocked:
            raise
        except ReleaseTrialBlocked as error:
            raise AcceptanceReceiptBlocked("Outside proposed release trial: " + str(error)) from None
        except (TypeError, ValueError, OSError, RuntimeError, zipfile.BadZipFile, subprocess.SubprocessError):
            raise AcceptanceReceiptBlocked("Candidate ZIP or exact Git object verification failed") from None
        yield repo, receipt


def _extract_git_members(archive, directory):
    entries = archive.infolist()
    if len(entries) != len(MEMBER_LIMITS) or {e.filename for e in entries} != MEMBER_LIMITS.keys():
        raise AcceptanceReceiptBlocked("Unexpected or duplicate candidate ZIP members")
    for entry in entries:
        mode = stat.S_IFMT(entry.external_attr >> 16)
        if mode not in (0, stat.S_IFREG) or not 0 < entry.file_size <= MEMBER_LIMITS[entry.filename]:
            raise AcceptanceReceiptBlocked("Candidate ZIP member is unsafe or oversized")
    receipt_path = directory / RECEIPT
    bundle_path = directory / BUNDLE
    for member, dest in ((RECEIPT, receipt_path), (BUNDLE, bundle_path)):
        with archive.open(member) as source, dest.open("xb") as output:
            shutil.copyfileobj(source, output)
    return bundle_path, receipt_path


def collect_candidate_artifact(run_id, expected_controller_sha, expected, read_json, read_archive, *, release_trial=False):
    """Use authenticated GETs, a private archive path and independently obtained Git identities.

    The current workflow uses a shared artifact name. Only attempt 1 can be
    attributed unambiguously until the producer writes attempt-specific metadata.
    Nothing in the archive is executed or allowed to grant publication authority.
    """
    if (not isinstance(expected, dict) or expected.keys() != set(EXACT_IDENTITIES)
            or any(not isinstance(value, str) or not SHA.fullmatch(value) for value in expected.values())):
        raise AcceptanceReceiptBlocked("Independent candidate and source SHAs are required")
    result = collect_main_candidate_run(run_id, expected_controller_sha, read_json)
    if result["run_attempt"] != 1:
        raise AcceptanceReceiptBlocked("Candidate artifact cannot be attributed to a rerun attempt")
    run_path = f"/actions/runs/{run_id}"
    run = read_json(run_path)
    if (not isinstance(run, dict) or run.get("id") != run_id or run.get("run_attempt") != 1
            or run.get("head_sha") != expected_controller_sha or run.get("conclusion") != "success"
            or run.get("status") != "completed" or run.get("head_branch") != "main"
            or run.get("event") != result["event"] or run.get("path") != WORKFLOW_PATH):
        raise AcceptanceReceiptBlocked("Run changed before artifact verification")
    artifact_id, size, digest = _artifact_metadata(run, read_json(f"{run_path}/artifacts?per_page=100"))
    trial = _inspect_archive(read_archive(artifact_id, size), size, digest, expected, release_trial)
    if read_json(run_path) != run:
        raise AcceptanceReceiptBlocked("Run changed during artifact verification")
    return {
        **result,
        "artifact_id": artifact_id,
        "artifact_size": size,
        "artifact_digest": digest,
        "candidate_and_artifacts_independently_verified": True,
        **expected,
        **trial,
    }
