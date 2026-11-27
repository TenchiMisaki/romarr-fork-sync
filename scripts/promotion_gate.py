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
AUTOMATED_RELEASE_POLICY = "official-upstream-version-metadata-v1"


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
    # Per-publication human privacy approval remains the default. The only
    # alternate route is a separately PUBLISHED, narrow official-upstream
    # automation policy with independently attested provenance and path scans.
    # Caller-provided booleans are NOT evidence: privileged code must first
    # validate these exact-run claims against trustworthy independent receipts.
    if not all(
        acceptance.get(check) == "PASS"
        for check in REQUIRED_CHECKS
        if check not in ("manual_privacy_review", "review_exact_head")
    ):
        raise PromotionBlocked("One or more mandatory validations are missing")
    if acceptance.get("review_exact_head") != "PASS" and not (
        authorization.get("approved_automated_review_policy") == AUTOMATED_RELEASE_POLICY
        and acceptance.get("release_version_only_eligible") is True
        and acceptance.get("automated_exact_head_review") == "PASS"
    ):
        raise PromotionBlocked("Exact-head review is missing")
    if acceptance.get("manual_privacy_review") != "PASS":
        if authorization.get("automated_upstream_exception_published") is not True:
            raise PromotionBlocked("Human privacy review missing; automation exception not published")
        if live.get("exact_official_public_upstream_provenance") is not True:
            raise PromotionBlocked("Official upstream publication provenance not independently verified")
        if live.get("no_new_unreviewed_fork_authored_content") is not True:
            raise PromotionBlocked("Candidate contains unreviewed fork-authored material")
        if live.get("unexpected_sensitive_paths_or_permissions") is not False:
            raise PromotionBlocked("Sensitive/unknown paths or workflow privileges require human review")
        for check in (
            "automated_privacy_path_review", "public_origin_commit_graph",
            "full_outgoing_payload_review", "security_exception_identity",
        ):
            if acceptance.get(check) != "PASS":
                raise PromotionBlocked("Narrow automatic privacy gate missing: " + check)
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
