"""Compose two existing read-only gates for a possible safe fast-forward.

This is an *inventory* boundary, not a secret scan, privacy approval,
verified remote-source observation, credential holder, or public publisher.
The caller must independently verify exact upstream/fork refs and run trusted
secret/content scanning of every enumerated historical blob and output tree.
"""
import os
from pathlib import Path
import subprocess

from scripts.check_fast_forward_tree import PreflightBlocked, inspect
from scripts.materialize_history_blobs import enumerate_blobs


class HistoryGateBlocked(ValueError):
    """Missing or unsafe local Git evidence; never interpret as publishable."""


def inventory(source, fork_sha, upstream_sha):
    """Return bounded counts after a read-only local Git-history inspection.

    Only strict ancestor relationships with exact checkout HEAD may succeed.
    The two imported inspectors are unchanged and fail closed independently.
    No output flag authorizes publication, delivery or source promotion.
    """
    if not isinstance(source, (str, os.PathLike)):
        raise HistoryGateBlocked("Missing local Git source directory")
    source = Path(source).resolve()
    try:
        paths = inspect(source, fork_sha, upstream_sha)
        blobs = enumerate_blobs(source, fork_sha, upstream_sha)
    except (PreflightBlocked, ValueError, OSError, subprocess.SubprocessError) as error:
        raise HistoryGateBlocked(
            "Read-only outgoing-history inventory blocked: " + type(error).__name__
        ) from None
    return {
        "outgoing_commits": paths["commits"],
        "changed_file_versions": paths["changed_file_versions"],
        "historical_blob_count": len(blobs),
        "historical_blob_bytes": sum(size for _oid, size in blobs),
        "path_preflight_passed": True,
        "full_history_blob_inventory_passed": True,
        "content_scanned": False,
        "source_independently_verified": False,
        "publisher_authorized": False,
        "remote_write": False,
    }
