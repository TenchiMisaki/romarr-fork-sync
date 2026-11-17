"""Reviewed fixture model retained for regression and recovery continuity.

The owner approved this exact exception on November 17, 2026. Active wrappers
independently hash source files and retain required per-blob scanner coverage.
This model has no CLI and grants no publication or activation authority.
"""
from scripts.adjudicate_scan import PUBLIC_FIXTURE_BLOB
from scripts.verify_history_scan import verify

SOUNDTRACK_PATH = "tests/soundtracks_support.py"
SOUNDTRACK_BLOB = "be5413a930121e137664633f64ddcbf482deccf9"
PUBLIC_SOURCE_COMMIT = "4ca16cd0810b56699d6808f2b67909213fd76710"
EXPECTED_BLOBS = {
    "tests/test_totp.py": PUBLIC_FIXTURE_BLOB,
    SOUNDTRACK_PATH: SOUNDTRACK_BLOB,
}
EXPECTED_LOCATIONS = {
    ("tests/test_totp.py", "generic-api-key", 23),
    ("tests/test_totp.py", "generic-api-key", 50),
    (SOUNDTRACK_PATH, "generic-api-key", 18),
}


def evaluate_tree_proposal(findings, actual_blobs):
    """Model only the exact three findings, using independently hashed blobs."""
    if actual_blobs != EXPECTED_BLOBS:
        return False
    if not isinstance(findings, list) or len(findings) != 3:
        return False
    found = set()
    for record in findings:
        if not isinstance(record, dict):
            return False
        path = record.get("File")
        if not isinstance(path, str):
            return False
        if path.startswith("/source/"):
            path = path[len("/source/"):]
        line = record.get("StartLine")
        end = record.get("EndLine")
        rule = record.get("RuleID")
        if (type(line) is not int or type(end) is not int
                or end != line or not isinstance(rule, str)):
            return False
        entry = (path, rule, line)
        if entry not in EXPECTED_LOCATIONS or entry in found:
            return False
        found.add(entry)
    return found == EXPECTED_LOCATIONS


def evaluate_raw_history_proposal(inventory, findings, scanner_exit):
    """Check the approved active history policy without granting write authority."""
    try:
        return verify(inventory, findings, scanner_exit) == len(inventory["blobs"])
    except (ValueError, TypeError, KeyError):
        return False
