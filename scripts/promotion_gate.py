"""Pure, write-free gates for any future fork-main promotion controller.

Inputs are *claims*, not attestations. A privileged publisher must verify each
claim directly from authoritative APIs and signed/run-bound evidence before
making even a non-force expected-head update. This module cannot push.
"""
import re

SHA = re.compile(r"^[0-9a-f]{40}$")
REQUIRED_CHECKS = (
    "source_tree_scan", "outgoing_history_scan", "manual_privacy_review",
    "python_tests", "docker_standard", "docker_browser", "windows_native_exe",
    "artifact_integrity", "review_exact_head",
)


class PromotionBlocked(ValueError):
    """A required safety gate is absent, stale, or inconsistent."""


def assess_promotion(manifest, live, acceptance, authorization):
    """Return immutable expected-head evidence or raise a fail-closed decision."""
    if any(not isinstance(x, dict) for x in (manifest, live, acceptance, authorization)):
        raise PromotionBlocked("Missing gate input")
    for key in ("fork_sha", "upstream_sha", "candidate_sha", "candidate_tree_sha"):
        value = manifest.get(key)
        if not isinstance(value, str) or not SHA.fullmatch(value):
            raise PromotionBlocked("Invalid manifest SHA: " + key)
    if live.get("fork_repository") != "TenchiMisaki/romarr":
        raise PromotionBlocked("Fork repository identity mismatch")
    if live.get("upstream_repository") != "BlizzHacker/romarr":
        raise PromotionBlocked("Upstream repository identity mismatch")
    if live.get("fork_branch") != "main" or live.get("upstream_branch") != "main":
        raise PromotionBlocked("Branch identity mismatch")
    if live.get("fork_sha") != manifest["fork_sha"]:
        raise PromotionBlocked("Fork head moved; candidate stale")
    if live.get("upstream_sha") != manifest["upstream_sha"]:
        raise PromotionBlocked("Upstream head moved; candidate stale")
    if manifest.get("upstream_git_rest_disagreement") is not False:
        raise PromotionBlocked("Git and REST source refs not independently reconciled")
    if live.get("git_rest_refs_agree") is not True:
        raise PromotionBlocked("Live independent ref verification missing")
    if manifest.get("remote_write") is not False or manifest.get("promotion_authorized") is not False:
        raise PromotionBlocked("Candidate manifest must not grant write authority")
    if manifest.get("disposition") != "merge-candidate":
        raise PromotionBlocked("Not an approved merge-candidate disposition")
    if live.get("candidate_parents") != [manifest["fork_sha"], manifest["upstream_sha"]]:
        raise PromotionBlocked("Candidate parent order/identity mismatch")
    if live.get("candidate_sha") != manifest["candidate_sha"]:
        raise PromotionBlocked("Candidate object differs from tested object")
    if live.get("candidate_tree_sha") != manifest["candidate_tree_sha"]:
        raise PromotionBlocked("Candidate tree differs from tested tree")
    if acceptance.get("exact_candidate_sha") != manifest["candidate_sha"]:
        raise PromotionBlocked("Validation does not match this candidate")
    if acceptance.get("exact_candidate_tree_sha") != manifest["candidate_tree_sha"]:
        raise PromotionBlocked("Validation does not match this source tree")
    if not all(acceptance.get(check) == "PASS" for check in REQUIRED_CHECKS):
        raise PromotionBlocked("One or more mandatory validations are missing")
    if authorization.get("reviewed_policy_published") is not True:
        raise PromotionBlocked("Protected merge policy not accepted")
    if authorization.get("specific_merge_permission") is not True:
        raise PromotionBlocked("Non-fast-forward merge not authorized for exact candidate")
    if authorization.get("publisher_credential_isolated") is not True:
        raise PromotionBlocked("Publisher security boundary not verified")
    if authorization.get("independent_postwrite_readback_available") is not True:
        raise PromotionBlocked("Independent readback mechanism unavailable")
    return {
        "expected_old_fork_sha": manifest["fork_sha"],
        "expected_upstream_sha": manifest["upstream_sha"],
        "candidate_sha": manifest["candidate_sha"],
        "candidate_tree_sha": manifest["candidate_tree_sha"],
        "write_performed": False,
    }
