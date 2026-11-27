"""Poll completed scheduled runs and publish only under an armed local policy."""
import argparse
import json
import os
from pathlib import Path
import re
import stat
import subprocess
import tempfile

from scripts.acceptance_receipts import AcceptanceReceiptBlocked, REPOSITORY, SHA, WORKFLOW_PATH
from scripts.candidate_artifact_evidence import EXACT_IDENTITIES, open_verified_archive
from scripts.guarded_fork_push import push_verified_fork
from scripts.promotion_gate import AUTOMATED_RELEASE_POLICY, PromotionBlocked
from scripts.read_acceptance_receipt import _authenticated_get
from scripts.read_candidate_artifact import download_artifact
from scripts.verified_git_bundle import git
from scripts.verify_scheduled_release import read_destination_rules, verify_scheduled_release

MERGE_IDENTITY = "ROMarr Reconciliation Candidate <reconciliation@users.noreply.github.com>"


def _gh_get(path, stdout):
    try:
        subprocess.run(["gh", "api", "--hostname", "github.com", "--method", "GET", f"repos/{REPOSITORY}{path}"],
                       stdout=stdout, stderr=subprocess.DEVNULL, stdin=subprocess.DEVNULL, timeout=120, check=True,
                       env={**os.environ, "GH_PROMPT_DISABLED": "1", "GH_NO_UPDATE_NOTIFIER": "1"})
    except (OSError, subprocess.SubprocessError):
        raise AcceptanceReceiptBlocked("Authenticated read-only GitHub CLI request failed") from None


def gh_read_json(path):
    with tempfile.TemporaryFile() as stream:
        _gh_get(path, stream)
        stream.seek(0)
        payload = stream.read(2_000_001)
    if len(payload) > 2_000_000:
        raise AcceptanceReceiptBlocked("GitHub CLI response too large")
    try:
        return json.loads(payload)
    except ValueError:
        raise AcceptanceReceiptBlocked("GitHub CLI returned invalid JSON") from None


def gh_read_archive(artifact_id, size, destination):
    with destination.open("xb") as stream:
        _gh_get(f"/actions/artifacts/{artifact_id}/zip", stream)
        if stream.tell() != size:
            raise AcceptanceReceiptBlocked("GitHub CLI artifact size differs from metadata")
    return destination


def _owner_only(path, directory=False):
    info = path.lstat()
    expected_type = stat.S_ISDIR if directory else stat.S_ISREG
    if info.st_uid != os.geteuid() or not expected_type(info.st_mode) or stat.S_IMODE(info.st_mode) & 0o077:
        raise PromotionBlocked("Publication policy and state require owner-only local storage")


def load_policy(path, expected_controller):
    _owner_only(path)
    with path.open("rb") as stream:
        policy = json.loads(stream.read(4097))
    expected = {
        "policy": AUTOMATED_RELEASE_POLICY,
        "controller": expected_controller,
        "destination": "TenchiMisaki/romarr:main",
    }
    if policy != expected:
        raise PromotionBlocked("No local opt-in for this controller and exact release policy")
    return policy["policy"]


def take_credential(credential_name, environment_name):
    fallback = os.environ.pop(environment_name, "")
    directory = os.environ.get("CREDENTIALS_DIRECTORY")
    if not directory:
        return fallback
    path = Path(directory, credential_name)
    if not path.is_file():
        return fallback
    with path.open("r", encoding="ascii") as stream:
        return stream.read(4097).rstrip("\n")


def latest_scheduled_run(read_json, controller):
    inventory = read_json("/actions/runs?branch=main&event=schedule&per_page=30")
    runs = inventory.get("workflow_runs") if isinstance(inventory, dict) else None
    if not isinstance(runs, list) or not all(isinstance(run, dict) for run in runs):
        raise AcceptanceReceiptBlocked("Missing scheduled run inventory")
    exact = [run for run in runs if run.get("path") == WORKFLOW_PATH and run.get("head_branch") == "main"
             and run.get("head_sha") == controller and run.get("event") == "schedule"]
    if not exact or exact[0].get("status") != "completed":
        return None
    for run in exact:
        if run.get("status") != "completed" or run.get("conclusion") != "success":
            raise AcceptanceReceiptBlocked("A newer scheduled candidate validation did not succeed")
        run_id = run.get("id")
        if type(run_id) is not int or run_id < 1:
            raise AcceptanceReceiptBlocked("Missing exact scheduled run ID")
        # A later cache hit has no candidate. Reuse the last complete artifact,
        # subject to full expiry, source freshness and exact-run checks below.
        response = read_json(f"/actions/runs/{run_id}/artifacts?per_page=100")
        artifacts = response.get("artifacts") if isinstance(response, dict) else None
        if not isinstance(artifacts, list) or response.get("total_count") != len(artifacts):
            raise AcceptanceReceiptBlocked("Incomplete candidate artifact inventory")
        if any(isinstance(item, dict) and item.get("name") == "romarr-release-identity-1"
               and item.get("expired") is False for item in artifacts):
            return run_id
    return None


def verify_outgoing_metadata(repo, receipt):
    candidate, fork, upstream = (receipt[key] for key in ("candidate_sha", "fork_sha", "upstream_sha"))
    outgoing = git("rev-list", f"{fork}..{candidate}", cwd=repo).splitlines()
    if len(outgoing) != 2 or set(outgoing) != {candidate, upstream} or receipt.get("resolution_id") != "git-clean-merge":
        raise PromotionBlocked("Outgoing history is outside the approved clean version-only merge")
    raw = git("cat-file", "commit", candidate, cwd=repo, binary=True)
    headers, separator, body = raw.partition(b"\n\n")
    lines = headers.splitlines()
    identity_and_date = re.escape(MERGE_IDENTITY.encode("ascii")) + rb" [0-9]{1,12} [+-][0-9]{4}"
    exact_objects = [f"tree {receipt['candidate_tree_sha']}".encode("ascii"),
                     f"parent {fork}".encode("ascii"), f"parent {upstream}".encode("ascii")]
    if (not separator or len(lines) != 5 or lines[:3] != exact_objects
            or not re.fullmatch(b"author " + identity_and_date, lines[3])
            or not re.fullmatch(b"committer " + identity_and_date, lines[4])
            or body != f"Merge commit '{upstream}' into HEAD\n".encode("ascii")):
        raise PromotionBlocked("Generated merge commit metadata is outside the approved public format")


def publish_candidate(repo, receipt, proof, policy_id, read_json, state, token, push=push_verified_fork):
    """Derive release approval from verified jobs and objects, not from candidate input flags."""
    if (policy_id != AUTOMATED_RELEASE_POLICY or any(proof.get(key) is not True for key in (
            "metadata_consistent", "candidate_and_artifacts_independently_verified",
            "public_git_rest_refs_matched_before_and_after", "effective_fork_branch_rules_match_trial",
            "release_version_only_eligible")) or receipt.get("release_version_only_eligible") is not True
            or any(not isinstance(receipt.get(key), str) or not SHA.fullmatch(receipt[key])
                   or receipt[key] != proof.get(key) for key in EXACT_IDENTITIES)):
        raise PromotionBlocked("The exact candidate has not passed the trusted release publication preflight")
    controller = read_json("/git/ref/heads/main")
    obj = controller.get("object") if isinstance(controller, dict) else None
    if (not isinstance(obj, dict) or controller.get("ref") != "refs/heads/main" or obj.get("type") != "commit"
            or obj.get("sha") != proof.get("controller_sha")):
        raise PromotionBlocked("The authorized controller revision is no longer on main")
    if not isinstance(token, str) or not token or token.strip() != token:
        raise PromotionBlocked("Fork-only publisher credential is missing")
    verify_outgoing_metadata(repo, receipt)
    _owner_only(state, directory=True)
    fork, upstream = receipt["fork_sha"], receipt["upstream_sha"]
    attempt = state / f"{fork}-{upstream}.json"
    try:
        with attempt.open("x", encoding="utf-8") as stream:
            json.dump({"candidate": receipt["candidate_sha"], "run": proof["run_id"]}, stream)
            stream.flush()
            os.fsync(stream.fileno())
        directory_fd = os.open(state, os.O_RDONLY | os.O_DIRECTORY)
        try:
            os.fsync(directory_fd)
        finally:
            os.close(directory_fd)
    except FileExistsError:
        raise PromotionBlocked("This source pair has a recorded publish attempt; reconcile before retrying") from None
    return push(
        repo, receipt, {
            **{key: receipt[key] for key in EXACT_IDENTITIES},
            "fork_repository": "TenchiMisaki/romarr", "upstream_repository": "BlizzHacker/romarr",
            "fork_branch": "main", "upstream_branch": "main", "candidate_parents": [fork, upstream],
            "git_rest_refs_agree": True, "destination_protection_approved": True,
            "exact_official_public_upstream_provenance": True,
            "no_new_unreviewed_fork_authored_content": True, "unexpected_sensitive_paths_or_permissions": False,
        }, {
            "exact_candidate_sha": receipt["candidate_sha"], "exact_candidate_tree_sha": receipt["candidate_tree_sha"],
            "release_version_only_eligible": True, "automated_exact_head_review": "PASS",
            # verify_scheduled_release demands named successful scan and platform steps.
            **dict.fromkeys(("source_tree_scan", "outgoing_history_scan", "python_tests", "docker_standard",
                             "docker_browser", "windows_native_exe", "artifact_integrity", "public_origin_commit_graph",
                             "automated_privacy_path_review", "full_outgoing_payload_review", "security_exception_identity"), "PASS"),
        }, {
            "approved_automated_review_policy": policy_id, "automated_upstream_exception_published": True,
            "reviewed_policy_published": True, "specific_merge_permission": True,
            "publisher_credential_isolated": True, "independent_postwrite_readback_available": True,
        }, token,
    )


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--controller", help="Reviewed ForkSync main SHA, required for publishing")
    parser.add_argument("--apply", action="store_true")
    parser.add_argument("--local-gh", action="store_true", help="Use existing GitHub CLI login for read-only polling")
    parser.add_argument("--policy-file", type=Path)
    parser.add_argument("--state-directory", type=Path)
    args = parser.parse_args()
    if (args.controller and not SHA.fullmatch(args.controller)
            or args.apply and not (args.controller and args.policy_file and args.state_directory)):
        parser.error("for apply, an exact controller SHA, policy and state paths are required")
    if args.apply and args.local_gh:
        parser.error("the existing GitHub CLI login is only supported for read-only polling")
    # Git verification subprocesses must not inherit either credential.
    try:
        read_token = take_credential("actions-read", "ROMARR_ACTIONS_READ_TOKEN")
        write_token = take_credential("fork-publish", "ROMARR_FORK_PUBLISH_TOKEN")

        def read_json(path):
            return gh_read_json(path) if args.local_gh else _authenticated_get(path, read_token)

        controller = args.controller
        if controller is None:
            ref = read_json("/git/ref/heads/main")
            obj = ref.get("object") if isinstance(ref, dict) else None
            if (not isinstance(obj, dict) or ref.get("ref") != "refs/heads/main"
                    or obj.get("type") != "commit" or not isinstance(obj.get("sha"), str) or not SHA.fullmatch(obj["sha"])):
                raise AcceptanceReceiptBlocked("Could not identify current ForkSync main")
            controller = obj["sha"]
        policy = load_policy(args.policy_file, controller) if args.apply else None
        run_id = latest_scheduled_run(read_json, controller)
        if run_id is None:
            print("NO_ACTION: no completed scheduled run for the trusted controller")
            return
        with tempfile.TemporaryDirectory(prefix="romarr-release-publisher-") as directory:
            spool = Path(directory)

            def read_archive(artifact_id, size):
                if args.local_gh:
                    return gh_read_archive(artifact_id, size, spool / f"{artifact_id}.zip")
                return download_artifact(artifact_id, size, spool / f"{artifact_id}.zip", read_token)

            proof = verify_scheduled_release(run_id, controller, read_json, read_archive)
            if proof.get("candidate_status") == "SKIPPED":
                print(json.dumps(proof, sort_keys=True))
                return
            proof.update(read_destination_rules(proof["fork_sha"]))
            if not args.apply:
                print(json.dumps(proof, sort_keys=True))
                return
            expected = {key: proof[key] for key in EXACT_IDENTITIES}
            with open_verified_archive(spool / f"{proof['artifact_id']}.zip", proof["artifact_size"],
                                       proof["artifact_digest"], expected, release_trial=True) as (repo, receipt):
                proof.update(read_destination_rules(receipt["fork_sha"]))
                result = publish_candidate(repo, receipt, proof, policy, read_json, args.state_directory, write_token)
            print(json.dumps(result, sort_keys=True))
    except (OSError, ValueError) as error:
        if isinstance(error, (OSError, json.JSONDecodeError)):
            raise SystemExit("BLOCKED: could not read trusted policy or write local publication state") from None
        raise SystemExit("BLOCKED: " + str(error)) from None


if __name__ == "__main__":
    main()
