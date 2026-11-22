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



class ApprovedSoundtrackHistoryTests(unittest.TestCase):
    def fixture(self):
        from verify_history_scan import APPROVED_SOUNDTRACK_BLOB
        path = "/source/" + APPROVED_SOUNDTRACK_BLOB + ".txt"
        inventory = {"blobs": [{"oid": APPROVED_SOUNDTRACK_BLOB, "line": 178},
                                {"oid": OID, "line": 4}]}
        records = [{"File": path, "RuleID": "github-pat", "StartLine": 178},
                   CANARY,
                   {"File": path, "RuleID": "generic-api-key",
                    "StartLine": 18, "EndLine": 18}]
        return inventory, records

    def test_exact_fixture_does_not_replace_canary(self):
        inventory, records = self.fixture()
        self.assertEqual(verify(inventory, records, 1), 2)
        for bad in (records[1:], records[:-1], records + [records[-1]]):
            with self.assertRaises(ValueError):
                verify(inventory, bad, 1)

    def test_wrong_blob_rule_line_or_extent_blocks(self):
        inventory, records = self.fixture()
        for key, value in (("File", PATH), ("RuleID", "github-pat"),
                           ("StartLine", 19), ("StartLine", True),
                           ("EndLine", 19), ("EndLine", None)):
            with self.subTest(key=key, value=value):
                bad = records[:-1] + [{**records[-1], key: value}]
                with self.assertRaises(ValueError):
                    verify(inventory, bad, 1)

    def test_other_secret_and_scanner_failure_block(self):
        inventory, records = self.fixture()
        with self.assertRaises(ValueError):
            verify(inventory, records + [{**records[-1], "File": PATH}], 1)
        for code in (0, 2, True):
            with self.assertRaises(ValueError):
                verify(inventory, records, code)



class ApprovedPluginDashboardHistoryTests(unittest.TestCase):
    def fixture(self):
        from verify_history_scan import APPROVED_PLUGIN_DASHBOARD_BLOB
        path = "/source/" + APPROVED_PLUGIN_DASHBOARD_BLOB + ".txt"
        inventory = {"blobs": [{"oid": APPROVED_PLUGIN_DASHBOARD_BLOB, "line": 200}]}
        records = [
            {"File": path, "RuleID": "github-pat", "StartLine": 200},
            {"File": path, "RuleID": "generic-api-key",
             "StartLine": 183, "EndLine": 183},
        ]
        return inventory, records

    def test_exact_fixture_does_not_replace_canary(self):
        inventory, records = self.fixture()
        self.assertEqual(verify(inventory, records, 1), 1)
        for bad in (records[1:], records[:-1], records + [records[-1]]):
            with self.assertRaises(ValueError):
                verify(inventory, bad, 1)

    def test_wrong_blob_rule_line_or_extent_blocks(self):
        inventory, records = self.fixture()
        for key, value in (("File", PATH), ("RuleID", "github-pat"),
                           ("StartLine", 184), ("StartLine", True),
                           ("EndLine", 184), ("EndLine", None)):
            with self.subTest(key=key, value=value):
                bad = records[:-1] + [{**records[-1], key: value}]
                with self.assertRaises(ValueError):
                    verify(inventory, bad, 1)
        wrong_inventory = {"blobs": [{"oid": "b" * 40, "line": 200}]}
        with self.assertRaises(ValueError):
            verify(wrong_inventory, records, 1)

    def test_exact_soundtrack_and_dashboard_can_coexist(self):
        from verify_history_scan import (
            APPROVED_PLUGIN_DASHBOARD_BLOB, APPROVED_SOUNDTRACK_BLOB,
        )
        dashboard = "/source/" + APPROVED_PLUGIN_DASHBOARD_BLOB + ".txt"
        soundtrack = "/source/" + APPROVED_SOUNDTRACK_BLOB + ".txt"
        inventory = {"blobs": [
            {"oid": APPROVED_PLUGIN_DASHBOARD_BLOB, "line": 200},
            {"oid": APPROVED_SOUNDTRACK_BLOB, "line": 178},
        ]}
        findings = [
            {"File": dashboard, "RuleID": "github-pat", "StartLine": 200},
            {"File": soundtrack, "RuleID": "github-pat", "StartLine": 178},
            {"File": dashboard, "RuleID": "generic-api-key",
             "StartLine": 183, "EndLine": 183},
            {"File": soundtrack, "RuleID": "generic-api-key",
             "StartLine": 18, "EndLine": 18},
        ]
        self.assertEqual(verify(inventory, findings, 1), 2)



if __name__ == "__main__":
    unittest.main()
