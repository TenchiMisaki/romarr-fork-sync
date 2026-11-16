"""Read-only, failure-closed remote identity validation for ROMarr sync v2.

This module never performs network or repository writes. Consumers must supply
independently retrieved exact Git-transport and GitHub REST ref observations.
"""
import re

SHA_RE = re.compile(r"^[0-9a-f]{40}$")


class SourceMismatch(ValueError):
    """Source identity or SHA observations cannot be trusted for a merge."""


def verify_git_rest_ref(repository, git_sha, rest_ref, rest_sha):
    """Confirm an exact named public repository main Git ref matches REST.

    Reject missing/invalid SHAs, wrong ref, or inconsistent independent reads.
    """
    if repository not in ("BlizzHacker/romarr", "TenchiMisaki/romarr"):
        raise SourceMismatch("Unexpected repository identity")
    if not isinstance(git_sha, str) or not SHA_RE.fullmatch(git_sha):
        raise SourceMismatch("Invalid Git transport tip")
    if rest_ref != "refs/heads/main":
        raise SourceMismatch("REST ref was not heads/main")
    if not isinstance(rest_sha, str) or not SHA_RE.fullmatch(rest_sha):
        raise SourceMismatch("Invalid REST ref tip")
    if git_sha != rest_sha:
        raise SourceMismatch("Git and REST main refs disagree")
    return git_sha


def select_readonly_candidate_sha(repository, git_sha, rest_ref, rest_sha):
    """Return (pinned SHA, transport_mismatch) for a disposable candidate only.

    A mismatched upstream transport ref may be diagnosed through an exact REST
    SHA fetch, but this result NEVER licenses automatic branch promotion.
    Fork ref disagreement always fails closed.
    """
    if repository not in ("BlizzHacker/romarr", "TenchiMisaki/romarr"):
        raise SourceMismatch("Unexpected repository identity")
    if rest_ref != "refs/heads/main":
        raise SourceMismatch("REST ref was not heads/main")
    for label, value in (("Git", git_sha), ("REST", rest_sha)):
        if not isinstance(value, str) or not SHA_RE.fullmatch(value):
            raise SourceMismatch(f"Invalid {label} ref SHA")
    if rest_sha == git_sha:
        return rest_sha, False
    if repository != "BlizzHacker/romarr":
        raise SourceMismatch("Fork Git and REST main refs disagree")
    return rest_sha, True
