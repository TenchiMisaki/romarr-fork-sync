#!/usr/bin/env python3
"""Fail closed unless the trusted scanner demonstrably inspected every blob.

The exporter appends a unique synthetic canary to each raw blob. A hidden MIME
or archive skip therefore produces a missing finding instead of a false PASS.
All expected canaries remain mandatory. Two owner-approved exact public synthetic\ntest fixture blob/rule/line findings are accepted; every other extra finding blocks.
"""
import argparse
import json
from pathlib import Path
import re
import sys

SHA = re.compile(r"[0-9a-f]{40}\Z")

APPROVED_SOUNDTRACK_BLOB = "be5413a930121e137664633f64ddcbf482deccf9"
APPROVED_PLUGIN_DASHBOARD_BLOB = "f9f0ff1ff351c79dbd7c19f9a12b710c5668c965"


def verify(inventory, findings, scanner_exit):
    if not isinstance(inventory, dict) or not isinstance(inventory.get("blobs"), list):
        raise ValueError("Missing trusted blob inventory")
    expected = {}
    for row in inventory["blobs"]:
        if not isinstance(row, dict) or not isinstance(row.get("oid"), str) or not SHA.fullmatch(row["oid"]):
            raise ValueError("Malformed trusted blob identity")
        if type(row.get("line")) is not int or row["line"] < 2:
            raise ValueError("Invalid expected canary line")
        filename = row.get("file", row["oid"] + ".txt")
        if not isinstance(filename, str):
            raise ValueError("Invalid trusted scan filename")
        segments = filename.split("/")
        if (not segments or filename.startswith("/")
                or any(not part or part in (".", "..", ".git") for part in segments)
                or any(ord(ch) < 32 or ord(ch) == 127 or ch == "\\" for ch in filename)
                or (len(segments) == 1 and filename != row["oid"] + ".txt")
                or (len(segments) > 1 and segments[0] != row["oid"])):
            raise ValueError("Unsafe or mismatched trusted scan path")
        path = "/source/" + filename
        if path in expected:
            raise ValueError("Duplicate trusted scan path")
        expected[path] = row["line"]
    if not expected:
        if scanner_exit != 0 or findings not in (None, []):
            raise ValueError("Empty history scanner result contradicts zero-blob inventory")
        return 0
    approved_fixtures = {
        "/source/" + APPROVED_SOUNDTRACK_BLOB + ".txt":
            ("generic-api-key", 18),
        "/source/" + APPROVED_PLUGIN_DASHBOARD_BLOB + ".txt":
            ("generic-api-key", 183),
    }
    fixtures_expected = {
        path: metadata for path, metadata in approved_fixtures.items()
        if path in expected
    }
    required_count = len(expected) + len(fixtures_expected)
    if (type(scanner_exit) is not int or scanner_exit != 1
            or not isinstance(findings, list) or len(findings) != required_count):
        raise ValueError("Scanner exit/findings do not cover every outgoing blob")
    found = set()
    fixture_seen = set()
    for finding in findings:
        if not isinstance(finding, dict):
            raise ValueError("Malformed scanner finding")
        path = finding.get("File")
        fixture = fixtures_expected.get(path)
        if (fixture is not None and path not in fixture_seen
                and finding.get("RuleID") == fixture[0]
                and type(finding.get("StartLine")) is int
                and type(finding.get("EndLine")) is int
                and finding["StartLine"] == finding["EndLine"] == fixture[1]):
            fixture_seen.add(path)
            continue
        if (path not in expected or path in found
                or finding.get("RuleID") != "github-pat"
                or type(finding.get("StartLine")) is not int
                or finding["StartLine"] != expected[path]):
            raise ValueError("Unexpected real finding or missing per-blob canary")
        found.add(path)
    if found != set(expected) or fixture_seen != set(fixtures_expected):
        raise ValueError("Incomplete per-blob scan coverage")
    return len(expected)


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--inventory", required=True, type=Path)
    parser.add_argument("--report", required=True, type=Path)
    parser.add_argument("--scanner-exit", required=True, type=int)
    args = parser.parse_args()
    try:
        inventory = json.loads(args.inventory.read_text(encoding="utf-8"))
        findings = json.loads(args.report.read_text(encoding="utf-8")) if args.report.exists() else None
        count = verify(inventory, findings, args.scanner_exit)
    except (OSError, ValueError, json.JSONDecodeError) as error:
        print("BLOCKED: historical scanner coverage/adjudication: " + type(error).__name__
              + ": " + str(error))
        # Diagnostics contain only aggregate rule identifiers and counts.
        # Never expose raw matching content, file names, paths or credentials.
        if isinstance(locals().get("inventory"), dict) and isinstance(locals().get("findings"), list):
            from collections import Counter
            expected = {
                "/source/" + row.get("file", row.get("oid", "") + ".txt"):
                row.get("line")
                for row in inventory.get("blobs", [])
                if isinstance(row, dict) and isinstance(row.get("oid"), str)
            }
            counters = Counter(
                str(item.get("RuleID", "invalid"))[:80]
                for item in findings if isinstance(item, dict)
            )
            canaries = sum(
                isinstance(item, dict) and item.get("RuleID") == "github-pat"
                and item.get("File") in expected
                and item.get("StartLine") == expected.get(item.get("File"))
                for item in findings
            )
            matching_paths = sum(
                isinstance(item, dict) and item.get("File") in expected
                for item in findings
            )
            observed = {
                item.get("File") for item in findings
                if isinstance(item, dict) and isinstance(item.get("File"), str)
            }
            missing_suffixes = Counter(
                (Path(path).suffix.lower()[:16] or "<none>")
                for path in expected if path not in observed
            )
            print("SANITIZED SCANNER SUMMARY: expected_aliases=%d findings=%d "
                  "matching_paths=%d exact_canaries=%d rule_counts=%s missing_suffixes=%s" % (
                      len(expected), len(findings), matching_paths, canaries,
                      sorted(counters.items()), sorted(missing_suffixes.items())))
        sys.exit(2)
    print("PASS: trusted scanner inspected all %d outgoing Git blobs; no unapproved findings" % count)


if __name__ == "__main__":
    main()
