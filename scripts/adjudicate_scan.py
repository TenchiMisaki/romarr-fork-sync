#!/usr/bin/env python3
"""Adjudicate only byte-identical, previously public TOTP test fixtures.

Never suppress arbitrary paths, changed source blobs, changed line numbers, or
unrecognized scan rules. Scanner reports remain private and are never uploaded.
"""
import argparse
import json
from pathlib import Path
import subprocess
import sys

PUBLIC_FIXTURE_PATH = "tests/test_totp.py"
PUBLIC_FIXTURE_BLOB = "8c6724d5ed3be5e3687a22cbc6aca533d435b96e"
ALLOWED = {("generic-api-key", 23), ("generic-api-key", 50)}


def evaluate(findings, fixture_blob):
    """Return (accepted, reason) without inspecting or printing secret values."""
    if findings == []:
        return True, "no scanner findings"
    if not isinstance(findings, list) or len(findings) != 2:
        return False, "unexpected finding count"
    if fixture_blob != PUBLIC_FIXTURE_BLOB:
        return False, "public test fixture blob differs"
    found = set()
    for item in findings:
        if not isinstance(item, dict):
            return False, "invalid scanner record"
        location = str(item.get("File", ""))
        if location not in ("/source/" + PUBLIC_FIXTURE_PATH, PUBLIC_FIXTURE_PATH):
            return False, "finding outside exact public test fixture"
        entry = (item.get("RuleID"), item.get("StartLine"))
        if entry not in ALLOWED or entry in found:
            return False, "unexpected rule, line, or duplicate"
        found.add(entry)
    if found != ALLOWED:
        return False, "missing approved fixture finding"
    return True, "two exact known public RFC TOTP test fixtures only"


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--source", type=Path, required=True)
    parser.add_argument("--report", type=Path, required=True)
    parser.add_argument("--scanner-exit", type=int, required=True)
    args = parser.parse_args()
    if args.scanner_exit not in (0, 1):
        raise ValueError("Scanner failed or returned unexpected exit status")
    if args.scanner_exit == 0 and not args.report.exists():
        print("PASS: scanner exited zero with no report")
        return
    if not args.report.is_file():
        raise ValueError("Scanner report missing")
    findings = json.loads(args.report.read_text(encoding="utf-8"))
    fixture = args.source / PUBLIC_FIXTURE_PATH
    if not fixture.is_file() or fixture.is_symlink():
        raise ValueError("Required public test fixture missing or symlinked")
    result = subprocess.run(
        ["git", "hash-object", "--", str(fixture)], check=True,
        capture_output=True, text=True, timeout=15,
    )
    accepted, reason = evaluate(findings, result.stdout.strip())
    if not accepted:
        raise ValueError("Security gate failed: " + reason)
    if args.scanner_exit == 0 and findings:
        raise ValueError("Scanner exit/report contradiction")
    print("PASS: " + reason + "; no other scanner findings")
    print("Exact fixture Git blob: " + PUBLIC_FIXTURE_BLOB)
    print("Scope: local Git working tree only; separate history scan still required")


if __name__ == "__main__":
    try:
        main()
    except (OSError, ValueError, subprocess.SubprocessError, json.JSONDecodeError) as exc:
        print("BLOCKED: scan adjudication failed: " + type(exc).__name__ + ": " + str(exc))
        sys.exit(2)
