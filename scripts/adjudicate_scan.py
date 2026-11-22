#!/usr/bin/env python3
"""Adjudicate only byte-identical, approved public test fixtures.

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
SOUNDTRACK_PATH = "tests/soundtracks_support.py"
SOUNDTRACK_BLOB = "be5413a930121e137664633f64ddcbf482deccf9"
PLUGIN_DASHBOARD_PATH = "tests/test_plugin_dashboard.py"
PLUGIN_DASHBOARD_BLOB = "f9f0ff1ff351c79dbd7c19f9a12b710c5668c965"


def evaluate(findings, fixture_blob, soundtrack_blob=None, plugin_dashboard_blob=None):
    """Accept only approved exact public fixtures with independently hashed blobs."""
    if findings == []:
        return True, "no scanner findings"
    if not isinstance(findings, list) or len(findings) not in (2, 3, 4):
        return False, "unexpected finding count"
    if fixture_blob != PUBLIC_FIXTURE_BLOB:
        return False, "public test fixture blob differs"
    expected = {(PUBLIC_FIXTURE_PATH, rule, line) for rule, line in ALLOWED}
    if len(findings) >= 3:
        if soundtrack_blob != SOUNDTRACK_BLOB:
            return False, "approved soundtrack fixture blob differs or is unverified"
        expected.add((SOUNDTRACK_PATH, "generic-api-key", 18))
    if len(findings) == 4:
        if plugin_dashboard_blob != PLUGIN_DASHBOARD_BLOB:
            return False, "approved plugin-dashboard fixture blob differs or is unverified"
        expected.add((PLUGIN_DASHBOARD_PATH, "generic-api-key", 183))
    found = set()
    for item in findings:
        if not isinstance(item, dict):
            return False, "invalid scanner record"
        location = item.get("File")
        if not isinstance(location, str):
            return False, "invalid scanner location"
        if location.startswith("/source/"):
            location = location[len("/source/"):]
        line = item.get("StartLine")
        rule = item.get("RuleID")
        if type(line) is not int or not isinstance(rule, str):
            return False, "invalid scanner rule or line"
        entry = (location, rule, line)
        if entry not in expected or entry in found:
            return False, "unexpected path, rule, line, or duplicate"
        if location == SOUNDTRACK_PATH and (
                type(item.get("EndLine")) is not int or item["EndLine"] != 18):
            return False, "unexpected soundtrack finding extent"
        if location == PLUGIN_DASHBOARD_PATH and (
                type(item.get("EndLine")) is not int or item["EndLine"] != 183):
            return False, "unexpected plugin-dashboard finding extent"
        found.add(entry)
    if found != expected:
        return False, "missing approved fixture finding"
    return True, "exact approved public test fixtures only"


def fixture_blob(source, relative_path):
    """Hash the actual regular source fixture without candidate Git filters."""
    fixture = source / relative_path
    if (not fixture.is_file() or fixture.is_symlink()
            or fixture.parent.is_symlink() or source.is_symlink()):
        raise ValueError("Required public test fixture missing or symlinked")
    result = subprocess.run(
        ["git", "hash-object", "--no-filters", "--", str(fixture)], check=True,
        capture_output=True, text=True, timeout=15,
    )
    return result.stdout.strip()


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
    totp_blob = fixture_blob(args.source, PUBLIC_FIXTURE_PATH)
    soundtrack_blob = None
    plugin_dashboard_blob = None
    if isinstance(findings, list) and len(findings) >= 3:
        soundtrack_blob = fixture_blob(args.source, SOUNDTRACK_PATH)
    if isinstance(findings, list) and len(findings) == 4:
        plugin_dashboard_blob = fixture_blob(args.source, PLUGIN_DASHBOARD_PATH)
    accepted, reason = evaluate(
        findings, totp_blob, soundtrack_blob, plugin_dashboard_blob
    )
    if not accepted:
        raise ValueError("Security gate failed: " + reason)
    if args.scanner_exit == 0 and findings:
        raise ValueError("Scanner exit/report contradiction")
    print("PASS: " + reason + "; no other scanner findings")
    print("Exact TOTP fixture Git blob: " + PUBLIC_FIXTURE_BLOB)
    if soundtrack_blob is not None:
        print("Exact approved soundtrack fixture Git blob: " + SOUNDTRACK_BLOB)
    if plugin_dashboard_blob is not None:
        print("Exact approved plugin-dashboard fixture Git blob: " + PLUGIN_DASHBOARD_BLOB)
    print("Scope: local Git working tree only; separate history scan still required")


if __name__ == "__main__":
    try:
        main()
    except (OSError, ValueError, subprocess.SubprocessError, json.JSONDecodeError) as exc:
        print("BLOCKED: scan adjudication failed: " + type(exc).__name__ + ": " + str(exc))
        sys.exit(2)
