"""Fail-closed acceptance tests for per-blob secret-scanner coverage."""
from pathlib import Path
import sys
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
from verify_history_scan import verify

OID = "a" * 40
PATH = "/source/" + OID + ".txt"
INVENTORY = {"head": "f" * 40, "blobs": [{"oid": OID, "line": 4}]}
CANARY = {"File": PATH, "RuleID": "github-pat", "StartLine": 4}


class VerifyHistoryScanTests(unittest.TestCase):
    def test_every_expected_canary_is_accepted(self):
        self.assertEqual(verify(INVENTORY, [CANARY], 1), 1)

    def test_empty_valid_history_accepts_no_findings(self):
        self.assertEqual(verify({"blobs": []}, [], 0), 0)
        self.assertEqual(verify({"blobs": []}, None, 0), 0)

    def test_skipped_binary_blob_is_blocked_even_on_scanner_exit_zero(self):
        with self.assertRaisesRegex(ValueError, "cover every outgoing"):
            verify(INVENTORY, [], 0)

    def test_missing_one_of_two_blobs_is_blocked(self):
        two = {"blobs": INVENTORY["blobs"] + [{"oid": "b" * 40, "line": 3}]}
        with self.assertRaises(ValueError):
            verify(two, [CANARY], 1)

    def test_unapproved_real_secret_finding_blocks(self):
        real = {"File": PATH, "RuleID": "generic-api-key", "StartLine": 1}
        with self.assertRaises(ValueError):
            verify(INVENTORY, [CANARY, real], 1)

    def test_wrong_canary_line_or_duplicate_blocks(self):
        with self.assertRaises(ValueError):
            verify(INVENTORY, [{**CANARY, "StartLine": 3}], 1)
        with self.assertRaises(ValueError):
            verify(INVENTORY, [CANARY, CANARY], 1)

    def test_invalid_or_missing_trusted_inventory_blocks(self):
        for bad in ({}, {"blobs": [{"oid": "notsha", "line": 3}]},
                    {"blobs": [{"oid": OID, "line": True}]},
                    {"blobs": [{"oid": OID, "line": 4}, {"oid": OID, "line": 4}]}):
            with self.subTest(bad=bad), self.assertRaises(ValueError):
                verify(bad, [CANARY], 1)


if __name__ == "__main__":
    unittest.main()
