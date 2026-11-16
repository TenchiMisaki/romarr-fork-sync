"""Pure policy for ROMarr fork-main synchronization v2.

No GitHub network, filesystem writes, or token access. Classification never
grants promotion authority; the isolated candidate and security gates do that.
"""
import re

SHA = re.compile(r"^[0-9a-f]{40}$")


class UnsafeSync(ValueError):
    """An unverified comparison must not update any branch."""


def _checked_sha(value, label):
    if not isinstance(value, str) or not SHA.fullmatch(value):
        raise UnsafeSync(f"Invalid {label} SHA")
    return value


def classify(upstream_sha, fork_sha, comparison):
    """Return identical, fast-forward, ahead-noop, or merge-candidate.

    The API comparison must be upstream main...fork main, not its reverse.
    This function does NOT authorize automatic promotion.
    """
    upstream_sha = _checked_sha(upstream_sha, "upstream")
    fork_sha = _checked_sha(fork_sha, "fork")
    if not isinstance(comparison, dict):
        raise UnsafeSync("Missing comparison")
    status = comparison.get("status")
    ahead, behind = comparison.get("ahead_by"), comparison.get("behind_by")
    base = (comparison.get("base_commit") or {}).get("sha")
    common = (comparison.get("merge_base_commit") or {}).get("sha")
    if (
        base != upstream_sha
        or type(ahead) is not int
        or type(behind) is not int
        or ahead < 0 or behind < 0
        or not isinstance(common, str)
        or not SHA.fullmatch(common)
    ):
        raise UnsafeSync("Comparison identity, counts, or merge-base invalid")
    if upstream_sha == fork_sha:
        if status == "identical" and ahead == behind == 0 and common == upstream_sha:
            return "identical"
        raise UnsafeSync("Equal branch heads contradict comparison")
    if status == "behind" and ahead == 0 and behind > 0 and common == fork_sha:
        return "fast-forward"
    if status == "ahead" and ahead > 0 and behind == 0 and common == upstream_sha:
        return "ahead-noop"
    if status == "diverged" and ahead > 0 and behind > 0 and common not in (upstream_sha, fork_sha):
        return "merge-candidate"
    raise UnsafeSync("Ambiguous or inconsistent branch ancestry")
