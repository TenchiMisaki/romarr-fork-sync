"""Read-only reconciliation of independently collected Git/REST observations.

This module performs no networking and cannot authorize a publisher. The caller
must independently authenticate each Git transport and GitHub REST response,
including repository identity and read time, before passing a snapshot. Two
consecutive internally consistent and unchanged observations are required.
"""
from scripts.source_integrity import SourceMismatch, verify_git_rest_ref

UPSTREAM = "BlizzHacker/romarr"
FORK = "TenchiMisaki/romarr"
REPOS = (UPSTREAM, FORK)
REQUIRED_FIELDS = frozenset(("repository", "git_sha", "rest_ref", "rest_sha"))


class SourceEvidenceBlocked(ValueError):
    """Incomplete, conflicting, or unstable source observations."""


def validate_stable_source_snapshots(observations):
    """Validate two stable dual-channel source snapshots; return read-only pins.

    This is a structural/consistency gate for ALREADY independently verified
    observations. It does not acquire refs, prove transport authenticity,
    grant privacy exceptions, certify branch protections, or perform writes.
    """
    if not isinstance(observations, list) or len(observations) != 2:
        raise SourceEvidenceBlocked("Exactly two consecutive snapshots required")
    accepted = []
    for snapshot in observations:
        if not isinstance(snapshot, dict) or set(snapshot) != set(REPOS):
            raise SourceEvidenceBlocked("Snapshot repository inventory mismatch")
        pinned = {}
        for repository in REPOS:
            record = snapshot[repository]
            if not isinstance(record, dict) or set(record) != REQUIRED_FIELDS:
                raise SourceEvidenceBlocked("Malformed dual-channel source observation")
            if record["repository"] != repository:
                raise SourceEvidenceBlocked("Repository identity mismatch")
            try:
                pinned[repository] = verify_git_rest_ref(
                    repository, record["git_sha"], record["rest_ref"],
                    record["rest_sha"]
                )
            except SourceMismatch as error:
                raise SourceEvidenceBlocked(str(error)) from error
        accepted.append(pinned)
    if accepted[0] != accepted[1]:
        raise SourceEvidenceBlocked("Source refs moved between stability observations")
    return {
        "upstream_sha": accepted[1][UPSTREAM],
        "fork_sha": accepted[1][FORK],
        "git_rest_refs_agree": True,
        "stable_observations": 2,
        "source_verified_independently": False,
        "publisher_authorized": False,
        "remote_write": False,
    }
