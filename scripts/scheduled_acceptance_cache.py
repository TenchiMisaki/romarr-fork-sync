"""Exact-key cache policy for duplicate scheduled ROMarr acceptance runs."""
from __future__ import annotations

import argparse
import re
import sys

_SHA = re.compile(r"[0-9a-f]{40}")
_RELATIONS = {"identical", "behind-only", "ahead-only", "diverged"}
_EVENTS = {"schedule", "workflow_dispatch", "pull_request"}


def cache_key(controller_sha: str, fork_sha: str, upstream_sha: str) -> str:
    """Return an exact cache key bound to all three tested input revisions."""
    for label, value in (
        ("controller", controller_sha),
        ("fork", fork_sha),
        ("upstream", upstream_sha),
    ):
        if not isinstance(value, str) or not _SHA.fullmatch(value):
            raise ValueError(f"invalid {label} SHA")
    return f"romarr-scheduled-acceptance-v1-{controller_sha}-{upstream_sha}-{fork_sha}"


def decision(event: str, relation: str, cache_hit: str) -> tuple[bool, bool]:
    """Return (run_full_acceptance, exact_success_cache_hit)."""
    if event not in _EVENTS:
        raise ValueError("unsupported workflow event")
    # Pull requests and manual runs do not need public scheduled-source outputs.
    if event != "schedule":
        return False, False
    if relation not in _RELATIONS:
        raise ValueError("unsupported source relation")
    if cache_hit not in {"", "true", "false"}:
        raise ValueError("invalid exact cache-hit value")
    if relation != "diverged":
        return False, False
    hit = cache_hit == "true"
    return not hit, hit


def main() -> int:
    parser = argparse.ArgumentParser()
    subparsers = parser.add_subparsers(dest="command", required=True)
    key_parser = subparsers.add_parser("key")
    key_parser.add_argument("--controller-sha", required=True)
    key_parser.add_argument("--fork-sha", required=True)
    key_parser.add_argument("--upstream-sha", required=True)
    decide_parser = subparsers.add_parser("decide")
    decide_parser.add_argument("--event", required=True)
    decide_parser.add_argument("--relation", required=True)
    decide_parser.add_argument("--cache-hit", default="")
    args = parser.parse_args()
    try:
        if args.command == "key":
            print(cache_key(args.controller_sha, args.fork_sha, args.upstream_sha))
            return 0
        run_full, hit = decision(args.event, args.relation, args.cache_hit)
        print(f"scan={'true' if run_full else 'false'}")
        print(f"cache_hit={'true' if hit else 'false'}")
        return 0
    except ValueError as exc:
        print(f"BLOCKED: {exc}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
