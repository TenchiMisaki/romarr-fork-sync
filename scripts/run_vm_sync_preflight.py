"""Independently read back the local merge after the tenchi-dev validation run."""
import argparse
import json
import os
from pathlib import Path
import re
import stat
import subprocess
import tempfile
import time

from scripts.guarded_fork_push import _push_one_ref, observe_published_fork
from scripts.promotion_gate import PromotionBlocked
from scripts.read_candidate_artifact import (
    PUBLIC_GIT_SOURCES,
    read_public_git_main,
    verify_public_source_agreement,
)
from scripts.release_trial import ReleaseTrialBlocked, assess_release_trial
from scripts.verify_scheduled_release import read_destination_rules
from scripts.verified_git_bundle import MAX_SIZE, SHA, digest_file

from scripts.vm_public_api import enable_vm_public_reads
from scripts.windows_candidate_gate import verify_or_start_windows
from scripts.nas_candidate_gate import verify_or_start_nas
from scripts.docker_candidate_gate import verify_or_start_docker
from scripts.candidate_validation_routes import checks_for_candidate
from scripts.quality_candidate_gate import required_quality_jobs, verify_or_start_quality

CONTROLLER = "afd97954356fc6f6e10b5eba819f4c37b9556aac"
CANDIDATE_REF = "refs/heads/romarr-local-candidate"
WRITE_URL = "ssh://git@ssh.github.com:443/TenchiMisaki/romarr.git"
HOST_KEY = "[ssh.github.com]:443 ssh-ed25519 AAAAC3NzaC1lZDI1NTE5AAAAIOMqqnkVzrm0SdG6UOoqKLsabgH5C9okWi0dh2l9GKJl\n"
READBACK_DELAYS = (0, 2, 5, 10, 20)


def require_private(path, directory=False):
    info = path.lstat()
    mode = stat.S_ISDIR if directory else stat.S_ISREG
    if info.st_uid != os.geteuid() or not mode(info.st_mode) or info.st_mode & 0o077:
        raise PromotionBlocked("Expected an owner-only VM evidence path")
    return info.st_size


def source_scope(git, receipt):
    """Allow only the exact, validated merge of the current public source pair."""
    fork = receipt["fork_sha"]
    upstream = receipt["upstream_sha"]
    candidate = receipt["candidate_sha"]
    expected_parents = [candidate, fork, upstream]
    if git("rev-list", "--parents", "-n", "1", candidate).split() != expected_parents:
        return False
    if git("merge-tree", "--write-tree", fork, upstream) != git("rev-parse", f"{candidate}^{{tree}}"):
        return False
    if git("rev-list", candidate, "--not", fork, upstream) != candidate:
        return False
    return True


def publish_local_candidate(work, repo, receipt, evidence, state, credential, windows_gate=False, docker_pin=None, quality_pin=None):
    if not evidence["local_publication_scope"]:
        return {"publication": "held-for-scope-review"}
    require_private(state, directory=True)
    verify_public_source_agreement(receipt)
    read_destination_rules(receipt["fork_sha"])
    known_hosts = work / "github-known-hosts"
    known_hosts.write_text(HOST_KEY, encoding="ascii")
    ssh = ["/usr/bin/ssh", "-F", "/dev/null", "-i", str(credential), "-o", "IdentitiesOnly=yes",
           "-o", "IdentityAgent=none", "-o", "BatchMode=yes", "-o", "StrictHostKeyChecking=yes",
           "-o", f"UserKnownHostsFile={known_hosts}", "-o", "GlobalKnownHostsFile=/dev/null",
           "-o", "HostKeyAlgorithms=ssh-ed25519", "-o", "ConnectTimeout=15"]
    routes = checks_for_candidate(str(repo), receipt["fork_sha"], receipt["candidate_sha"])
    windows = {}
    docker = {}
    quality = {}
    if len(required_quality_jobs(routes)) > 1:
        if quality_pin is None:
            return {"publication": "quality-candidate-workflow-not-configured"}
        quality_result = verify_or_start_quality(
            work, repo, receipt, state, ssh, pin=quality_pin, routes=routes,
            local_router=Path(__file__).with_name("candidate_validation_routes.py"),
        )
        quality = ({"quality_candidate": "pending"} if quality_result is None else
                   {"quality_candidate": "verified", "quality_run_id": quality_result["run_id"]})
    if routes.docker == "hosted":
        if docker_pin is None:
            return {"publication": "docker-candidate-workflow-not-configured"}
        docker_result = verify_or_start_docker(work, repo, receipt, state, ssh, pin=docker_pin)
        docker = ({"docker_candidate": "pending"} if docker_result is None else
                  {"docker_candidate": "verified", "docker_run_id": docker_result["run_id"]})
    if windows_gate:
        checked = verify_or_start_windows(work, repo, receipt, state, ssh)
        nas = {}
        if routes.nas:
            nas_result = verify_or_start_nas(work, repo, receipt, state, ssh)
            if nas_result is None:
                nas = {"nas_candidate": "pending"}
            else:
                nas = {"nas_candidate": "verified", "nas_run_id": nas_result["run_id"]}
        if checked is None:
            return {"publication": "waiting-for-windows-candidate", "windows_native": "pending", **nas, **docker, **quality}
        windows = {"windows_native": "verified", "windows_run_id": checked["run_id"], **nas}
        if nas.get("nas_candidate") == "pending":
            return {"publication": "waiting-for-nas-candidate", **windows, **docker, **quality}
        verify_public_source_agreement(receipt)
        read_destination_rules(receipt["fork_sha"])
    if docker.get("docker_candidate") == "pending":
        return {"publication": "waiting-for-docker-candidate", **windows, **docker, **quality}
    if quality.get("quality_candidate") == "pending":
        return {"publication": "waiting-for-quality-candidate", **windows, **docker, **quality}
    if docker or quality:
        verify_public_source_agreement(receipt)
        read_destination_rules(receipt["fork_sha"])
    old, upstream = receipt["fork_sha"], receipt["upstream_sha"]
    candidate, tree = receipt["candidate_sha"], receipt["candidate_tree_sha"]
    try:
        with (state / f"{old}-{upstream}").open("x", encoding="ascii") as attempt:
            attempt.write(candidate + "\n")
            attempt.flush()
            os.fsync(attempt.fileno())
    except FileExistsError:
        return {"publication": "previous-attempt-needs-readback"}
    directory_fd = os.open(state, os.O_RDONLY | os.O_DIRECTORY)
    try:
        os.fsync(directory_fd)
    finally:
        os.close(directory_fd)
    try:
        _push_one_ref(repo, WRITE_URL, candidate, old, upstream, tree, ssh=ssh)
    except (OSError, subprocess.SubprocessError):
        pass
    wanted = {"head": candidate, "tree": tree, "parents": [old, upstream]}
    for attempt, delay in enumerate(READBACK_DELAYS, 1):
        time.sleep(delay)
        try:
            if observe_published_fork(candidate) == wanted:
                return {"publication": "verified-direct-update", "write_performed": True,
                        "readback_attempts": attempt, **windows, **docker, **quality}
        except ValueError:
            pass
        print(f"Publication readback {attempt}/{len(READBACK_DELAYS)} is pending after {delay}s interval", flush=True)
    return {"publication": "write-not-confirmed-do-not-retry", "readback_attempts": len(READBACK_DELAYS)}


def read_record(record, expected, publish=None):
    if not record.exists():
        return {"status": "waiting-for-local-validation"}
    require_private(record, directory=True)
    result = record / "result"
    if not result.exists():
        return {"status": "waiting-for-local-validation"}
    if require_private(result) > 4096:
        raise PromotionBlocked("Unexpected local result size")
    lines = result.read_text(encoding="ascii").splitlines()
    fields = dict(line.split("=", 1) for line in lines)
    deferred = fields.get("exit") == "75" and "1" in {
        fields.get("docker_hosted_required"), fields.get("linux_hosted_required"),
    }
    if (len(fields) != len(lines)
            or fields.get("checks_exit") != "0" or fields.get("cleanup_exit") != "0"
            or (fields.get("exit") != "0" and not deferred)):
        return {"status": "local-validation-failed-or-unverified"}
    bundle = record / "candidate.bundle"
    if not bundle.exists() and not (record / "identity").exists():
        if deferred:
            raise PromotionBlocked("Deferred Docker validation is missing a candidate")
        return {"status": "no-candidate"}
    identity = record / "identity"
    if require_private(identity) != 82 or not 100 <= require_private(bundle) <= MAX_SIZE:
        raise PromotionBlocked("Invalid local Git evidence size")
    candidate, tree = identity.read_text(encoding="ascii").splitlines()
    if not SHA.fullmatch(candidate) or not SHA.fullmatch(tree):
        raise PromotionBlocked("Invalid candidate identity")
    receipt = {**expected, "candidate_sha": candidate, "candidate_tree_sha": tree}
    for name in ("tree.json", "raw.json", "paths.json"):
        path = record / name
        if not path.is_file() or path.is_symlink() or not path.stat().st_size:
            raise PromotionBlocked("Exact candidate scan evidence is missing")

    with tempfile.TemporaryDirectory(prefix="romarr-vm-sync-readback-") as temporary:
        work = Path(temporary)
        repo = work / "repo"
        environment = {"PATH": os.defpath, "HOME": temporary, "XDG_CONFIG_HOME": temporary,
                       "GIT_CONFIG_NOSYSTEM": "1", "GIT_CONFIG_GLOBAL": os.devnull,
                       "GIT_TERMINAL_PROMPT": "0"}

        def git(*args, cwd=repo, binary=False):
            result = subprocess.run(
                ["git", "-c", "core.hooksPath=/dev/null", *args], cwd=cwd, env=environment,
                capture_output=True, timeout=120, check=True,
            )
            return result.stdout if binary else result.stdout.decode("utf-8").strip()

        git("init", "--bare", str(repo), cwd=work)
        if git("bundle", "list-heads", str(bundle)) != f"{candidate} {CANDIDATE_REF}":
            raise PromotionBlocked("Unexpected local bundle refs")
        git("fetch", "--no-tags", str(bundle), f"{CANDIDATE_REF}:{CANDIDATE_REF}")
        fork, upstream = expected["fork_sha"], expected["upstream_sha"]
        if (git("rev-parse", f"{candidate}^{{tree}}") != tree
                or git("rev-list", "--parents", "-n", "1", candidate).split() != [candidate, fork, upstream]):
            raise PromotionBlocked("Candidate tree or merge parents do not match the local receipt")
        if git("merge-tree", "--write-tree", fork, upstream) != tree:
            raise PromotionBlocked("Candidate differs from the clean merge of the verified public sources")
        if git("rev-list", candidate, "--not", fork, upstream) != candidate:
            raise PromotionBlocked("Candidate introduces commits from outside the verified source pair")
        changed = git("diff", "--name-only", "-z", fork, candidate, binary=True).split(b"\0")[:-1]
        evidence = {**receipt, "changed_paths": len(changed), "bundle_sha256": digest_file(bundle)}
        try:
            evidence.update(assess_release_trial(receipt, git))
        except ReleaseTrialBlocked as error:
            evidence.update(release_version_only_eligible=False, release_trial_reason=str(error))
        evidence["local_publication_scope"] = source_scope(git, receipt)
        if not evidence["local_publication_scope"]:
            evidence["publication_scope_reason"] = "Candidate is not the exact clean merge of the verified fork/upstream pair"
        evidence.update(read_destination_rules(expected["fork_sha"]) if publish else {})
        if deferred:
            routes = checks_for_candidate(str(repo), fork, candidate)
            for field, route in (("docker_hosted_required", routes.docker),
                                 ("linux_hosted_required", routes.linux)):
                if (fields.get(field, "0") == "1") != (route == "hosted"):
                    raise PromotionBlocked("Deferred validation evidence disagrees with candidate inputs")
        if publish:
            evidence.update(publish(work, repo, receipt, evidence))
    return {**evidence, "status": "locally-verified-merge"}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--state-directory", type=Path, required=True)
    parser.add_argument("--publish-state", type=Path, help="Enable the direct update under the local publication scope")
    parser.add_argument("--windows-gate", action="store_true", help="Require a verified exact-candidate Windows run")
    for name in ("docker", "quality"):
        parser.add_argument(f"--{name}-workflow-pin", nargs=3, metavar=("BASE", "TREE", "WORKFLOW_ID"))
    args = parser.parse_args()

    def workflow_pin(value):
        if value is None:
            return None
        base, tree, workflow = value
        if not (SHA.fullmatch(base) and SHA.fullmatch(tree) and workflow.isascii()
                and workflow.isdecimal() and int(workflow) > 0):
            parser.error("Invalid candidate workflow pin")
        return base, tree, int(workflow)

    docker_pin = workflow_pin(args.docker_workflow_pin)
    quality_pin = workflow_pin(args.quality_workflow_pin)
    if args.windows_gate and not args.publish_state:
        parser.error("--windows-gate requires --publish-state")
    evidence = {"write_performed": False}
    try:
        require_private(args.state_directory, directory=True)
        credentials = os.environ.get("CREDENTIALS_DIRECTORY")
        if args.publish_state and credentials:
            enable_vm_public_reads(Path(credentials))
        expected = {key: read_public_git_main(url) for key, url in PUBLIC_GIT_SOURCES.items()}
        verify_public_source_agreement(expected)
        record = args.state_directory / f"{expected['fork_sha']}-{expected['upstream_sha']}-{CONTROLLER}"
        publish = None
        if args.publish_state:
            os.umask(0o077)
            if not credentials:
                raise PromotionBlocked("Isolated fork deploy credential unavailable")
            key = Path(credentials) / "fork-sync-key"
            require_private(key)
            def publish(work, repo, receipt, proof):
                return publish_local_candidate(work, repo, receipt, proof, args.publish_state, key, args.windows_gate, docker_pin, quality_pin)
        evidence.update(expected, **read_record(record, expected, publish))
        if evidence["status"] == "locally-verified-merge":
            if not publish:
                evidence.update(read_destination_rules(expected["fork_sha"]))
                verify_public_source_agreement(expected)
            evidence.update(publisher_enabled=bool(publish))
            evidence.setdefault("windows_native", "not-tested-by-this-service")
    except (OSError, ValueError, subprocess.SubprocessError) as error:
        # Git stderr, paths, and auth details are not written to the journal.
        message = str(error) if isinstance(error, (PromotionBlocked, ReleaseTrialBlocked)) else type(error).__name__
        evidence.update(status="preflight-blocked", reason=message)
    print(json.dumps(evidence, sort_keys=True))


if __name__ == "__main__":
    main()
