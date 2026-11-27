"""Send one non-force Git update after independently verified promotion gates."""
import base64
import os
from pathlib import Path
import shlex
import subprocess
import tempfile
import urllib.request

from scripts.acceptance_receipts import AcceptanceReceiptBlocked
from scripts.promotion_gate import SHA, PromotionBlocked, assess_promotion
from scripts.read_acceptance_receipt import _read_github_json
from scripts.read_candidate_artifact import PUBLIC_GIT_SOURCES, PUBLIC_SOURCES, verify_public_source_agreement

FORK_URL = PUBLIC_GIT_SOURCES["fork_sha"]
TARGET_REF = "refs/heads/main"
HOOK = """#!/bin/sh
set -eu
[ "$#" = 2 ] && [ "$1" = "$FORKSYNC_DESTINATION" ] && [ "$2" = "$FORKSYNC_DESTINATION" ] || exit 1
IFS=' ' read -r local_ref candidate remote_ref old
[ "$local_ref" = "$FORKSYNC_CANDIDATE" ] && [ "$candidate" = "$FORKSYNC_CANDIDATE" ] || exit 1
[ "$remote_ref" = refs/heads/main ] && [ "$old" = "$FORKSYNC_EXPECTED_OLD" ] || exit 1
if IFS= read -r extra; then exit 1; fi
"""


def _run_git(repo, env, *args):
    return subprocess.run(["git", *args], cwd=repo, env=env, text=True,
                          capture_output=True, check=False, timeout=120)


def _push_one_ref(repo, destination, candidate, expected_old, upstream, tree, token=None, ssh=None):
    # Carry no inherited Git config or repository overrides into a write-capable subprocess.
    with tempfile.TemporaryDirectory(prefix="romarr-guarded-push-") as directory:
        work = Path(directory)
        hook = work / "pre-push"
        hook.write_text(HOOK, encoding="ascii", newline="\n")
        hook.chmod(0o700)
        env = {
            "PATH": os.defpath, "HOME": directory, "XDG_CONFIG_HOME": directory,
            "GIT_CONFIG_NOSYSTEM": "1", "GIT_CONFIG_GLOBAL": os.devnull,
            "GIT_TERMINAL_PROMPT": "0", "GIT_LFS_SKIP_PUSH": "1",
            "FORKSYNC_DESTINATION": destination, "FORKSYNC_CANDIDATE": candidate,
            "FORKSYNC_EXPECTED_OLD": expected_old,
        }
        bare = _run_git(repo, env, "rev-parse", "--is-bare-repository")
        if bare.returncode or bare.stdout.strip() != "true":
            raise PromotionBlocked("Guarded push requires an isolated verified bare repository")
        parents = _run_git(repo, env, "rev-list", "--parents", "-n", "1", candidate)
        observed_tree = _run_git(repo, env, "rev-parse", f"{candidate}^{{tree}}")
        if (parents.returncode or parents.stdout.split() != [candidate, expected_old, upstream]
                or observed_tree.returncode or observed_tree.stdout.strip() != tree):
            raise PromotionBlocked("Local publish object does not match the verified merge")
        if token is not None:
            basic = base64.b64encode(("x-access-token:" + token).encode("ascii")).decode("ascii")
            env.update(GIT_CONFIG_COUNT="1", GIT_CONFIG_KEY_0="http.https://github.com/.extraHeader",
                       GIT_CONFIG_VALUE_0="Authorization: Basic " + basic)
        if ssh is not None:
            env["GIT_SSH_COMMAND"] = shlex.join(ssh)
        return _run_git(repo, env, "-c", f"core.hooksPath={work}", "-c", "credential.helper=",
                        "-c", "http.followRedirects=false", "push", "--porcelain", "--no-follow-tags",
                        "--recurse-submodules=no", destination, f"{candidate}:{TARGET_REF}")


def observe_published_fork(candidate, read_request=_read_github_json):
    """Read the fork's exact ref and candidate commit independently of Git push."""
    if not isinstance(candidate, str) or not SHA.fullmatch(candidate):
        raise PromotionBlocked("Invalid candidate for fork readback")
    root = PUBLIC_SOURCES["fork_sha"]
    headers = {"Accept": "application/vnd.github+json", "Cache-Control": "no-cache"}
    ref = read_request(urllib.request.Request(root + "/git/ref/heads/main", headers=headers))
    if (ref.get("ref") != TARGET_REF or ref.get("url") != root + "/git/refs/heads/main"
            or not isinstance(ref.get("object"), dict) or ref["object"].get("type") != "commit"
            or ref["object"].get("sha") != candidate):
        raise PromotionBlocked("Published candidate is absent from the exact fork ref; no retry")
    url = root + "/git/commits/" + candidate
    record = read_request(urllib.request.Request(url, headers=headers))
    parents = record.get("parents")
    tree = record.get("tree")
    if (record.get("sha") != candidate or record.get("url") != url or not isinstance(tree, dict)
            or not isinstance(parents, list) or not all(isinstance(parent, dict) for parent in parents)):
        raise PromotionBlocked("Published candidate object readback is invalid; no retry")
    return {"head": candidate, "tree": tree.get("sha"), "parents": [p.get("sha") for p in parents]}


def push_verified_fork(repo, manifest, live, acceptance, authorization, token, observe_fork=observe_published_fork):
    """Publish using a verified bare repo and a fresh independent destination-read adapter.

    Only a trusted publisher can call this with authenticated gate evidence. Call
    once. Any uncertain result must be reconciled by readback before another run.
    """
    plan = assess_promotion(manifest, live, acceptance, authorization)
    if acceptance.get("release_version_only_eligible") is not True:
        raise PromotionBlocked("Version-only eligibility evidence missing")
    if live.get("destination_protection_approved") is not True:
        raise PromotionBlocked("Branch protection and required checks have not been verified")
    if not isinstance(token, str) or not token or not token.isascii() or any(c.isspace() for c in token):
        raise PromotionBlocked("Isolated, destination-scoped publishing credential missing")
    old, upstream = plan["expected_old_fork_sha"], plan["expected_upstream_sha"]
    candidate, tree = plan["candidate_sha"], plan["candidate_tree_sha"]
    try:
        verify_public_source_agreement({"fork_sha": old, "upstream_sha": upstream})
    except AcceptanceReceiptBlocked as error:
        raise PromotionBlocked(str(error)) from None
    # The hook checks the remote's advertised old tip. Git's receive-pack then
    # rejects a competing reference update between that advertisement and the write.
    try:
        outcome = _push_one_ref(repo, FORK_URL, candidate, old, upstream, tree, token)
    except (OSError, subprocess.SubprocessError):
        outcome = None
    try:
        observed = observe_fork(candidate)
    except AcceptanceReceiptBlocked:
        raise PromotionBlocked("Independent readback failed; reconcile the fork ref before another attempt") from None
    if (not isinstance(observed, dict) or observed.get("head") != candidate
            or observed.get("tree") != tree or observed.get("parents") != [old, upstream]):
        raise PromotionBlocked("Publication not confirmed by independent fork readback; no retry")
    # A successful readback can confirm that the exact result landed despite an interrupted response.
    try:
        verify_public_source_agreement({"fork_sha": candidate, "upstream_sha": upstream})
        live_sources = "MATCHED"
    except AcceptanceReceiptBlocked:
        live_sources = "ADVANCED_OR_UNVERIFIED"
    return {"verified_head": candidate, "write_verified": True,
            "push_acknowledged": outcome is not None and outcome.returncode == 0,
            "post_update_sources": live_sources}
