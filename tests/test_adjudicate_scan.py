"""Regression checks for narrowly scoped inherited public test fixtures."""
import unittest
from scripts.adjudicate_scan import evaluate, PUBLIC_FIXTURE_BLOB

def fixture(line):
    return {"File":"/source/tests/test_totp.py","RuleID":"generic-api-key","StartLine":line}

class ScanAdjudicationTests(unittest.TestCase):
    def test_no_findings(self):
        self.assertTrue(evaluate([], "unused")[0])

    def test_exact_known_public_fixture(self):
        self.assertTrue(evaluate([fixture(23), fixture(50)], PUBLIC_FIXTURE_BLOB)[0])

    def test_unknown_file(self):
        a=fixture(23);a["File"]="/source/romarr/auth.py"
        self.assertFalse(evaluate([a,fixture(50)], PUBLIC_FIXTURE_BLOB)[0])

    def test_different_blob(self):
        self.assertFalse(evaluate([fixture(23),fixture(50)], "bad")[0])

    def test_new_line(self):
        self.assertFalse(evaluate([fixture(23),fixture(51)], PUBLIC_FIXTURE_BLOB)[0])

    def test_duplicate(self):
        self.assertFalse(evaluate([fixture(23),fixture(23)], PUBLIC_FIXTURE_BLOB)[0])

    def test_third_finding(self):
        self.assertFalse(evaluate([fixture(23),fixture(50),fixture(23)], PUBLIC_FIXTURE_BLOB)[0])

    def test_different_rule(self):
        a=fixture(50);a["RuleID"]="github-pat"
        self.assertFalse(evaluate([fixture(23),a], PUBLIC_FIXTURE_BLOB)[0])

    def test_invalid_json_shape(self):
        self.assertFalse(evaluate({"File":"/source/tests/test_totp.py"}, PUBLIC_FIXTURE_BLOB)[0])


# The retained fixture model and active gate require independently verified blobs.
from copy import deepcopy
from scripts.proposed_soundtrack_fixture import (
    EXPECTED_BLOBS, SOUNDTRACK_BLOB, SOUNDTRACK_PATH,
    evaluate_tree_proposal, evaluate_raw_history_proposal,
)


def proposed_findings():
    return [
        {"File": "/source/tests/test_totp.py", "RuleID": "generic-api-key",
         "StartLine": line, "EndLine": line} for line in (23, 50)
    ] + [{"File": "/source/" + SOUNDTRACK_PATH, "RuleID": "generic-api-key",
          "StartLine": 18, "EndLine": 18}]


class DormantSoundtrackProposalTests(unittest.TestCase):
    def test_active_gate_blocks_third_without_verified_soundtrack_blob(self):
        self.assertFalse(evaluate(proposed_findings(), PUBLIC_FIXTURE_BLOB)[0])

    def test_exact_tree_proposal(self):
        self.assertTrue(evaluate_tree_proposal(proposed_findings(), EXPECTED_BLOBS))

    def test_exact_relative_paths(self):
        records = proposed_findings()
        for record in records:
            record["File"] = record["File"].removeprefix("/source/")
        self.assertTrue(evaluate_tree_proposal(records, EXPECTED_BLOBS))

    def test_tree_count_and_shape(self):
        records = proposed_findings()
        for bad in (None, {}, [], records[:2], records + [records[-1]], [None] * 3):
            with self.subTest(bad_type=type(bad).__name__):
                self.assertFalse(evaluate_tree_proposal(bad, EXPECTED_BLOBS))

    def test_tree_source_identity(self):
        for path in EXPECTED_BLOBS:
            bad = dict(EXPECTED_BLOBS)
            bad[path] = "0" * 40
            self.assertFalse(evaluate_tree_proposal(proposed_findings(), bad))
        self.assertFalse(evaluate_tree_proposal(proposed_findings(), {}))

    def test_tree_metadata_and_traversal(self):
        for key, values in {
            "File": ["/source/tests/../tests/soundtracks_support.py",
                     "/other/" + SOUNDTRACK_PATH, "/source/" + SOUNDTRACK_PATH + ".bak",
                     "../" + SOUNDTRACK_PATH, None],
            "RuleID": ["github-pat", "", None, []],
            "StartLine": [17, 19, "18", True, None],
            "EndLine": [19, "18", True, None],
        }.items():
            for value in values:
                with self.subTest(key=key, value=value):
                    records = proposed_findings()
                    records[-1][key] = value
                    self.assertFalse(evaluate_tree_proposal(records, EXPECTED_BLOBS))

    def test_tree_duplicate_and_reordered(self):
        records = proposed_findings()
        self.assertTrue(evaluate_tree_proposal(records[::-1], EXPECTED_BLOBS))
        records[-1] = records[0]
        self.assertFalse(evaluate_tree_proposal(records, EXPECTED_BLOBS))

    def history(self):
        other = "1" * 40
        inventory = {"blobs": [{"oid": SOUNDTRACK_BLOB, "line": 178},
                                {"oid": other, "line": 9}]}
        findings = [
            {"File": "/source/" + row["oid"] + ".txt",
             "RuleID": "github-pat", "StartLine": row["line"]}
            for row in inventory["blobs"]
        ] + [{"File": "/source/" + SOUNDTRACK_BLOB + ".txt",
              "RuleID": "generic-api-key", "StartLine": 18, "EndLine": 18}]
        return inventory, findings

    def test_exact_history_proposal(self):
        inventory, records = self.history()
        self.assertTrue(evaluate_raw_history_proposal(inventory, records, 1))

    def test_missing_or_duplicate_canary(self):
        inventory, records = self.history()
        for bad in (records[1:], records + [records[0]]):
            self.assertFalse(evaluate_raw_history_proposal(inventory, bad, 1))

    def test_unknown_history_finding(self):
        inventory, records = self.history()
        extra = dict(records[-1], File="/source/" + "1" * 40 + ".txt")
        self.assertFalse(evaluate_raw_history_proposal(inventory, records + [extra], 1))

    def test_history_fixture_identity_and_duplicate(self):
        inventory, records = self.history()
        bad = deepcopy(inventory)
        bad["blobs"][0]["oid"] = "2" * 40
        self.assertFalse(evaluate_raw_history_proposal(bad, records, 1))
        self.assertFalse(evaluate_raw_history_proposal(inventory, records + [records[-1]], 1))

    def test_history_metadata_and_exit(self):
        inventory, records = self.history()
        for key, value in (("StartLine", 19), ("EndLine", 19),
                           ("StartLine", True), ("RuleID", "github-pat")):
            bad = deepcopy(records)
            bad[-1][key] = value
            self.assertFalse(evaluate_raw_history_proposal(inventory, bad, 1))
        for exit_code in (0, 2):
            self.assertFalse(evaluate_raw_history_proposal(inventory, records, exit_code))

    def test_history_missing_fixture_and_malformed(self):
        inventory, records = self.history()
        for bad_inventory in ({}, {"blobs": []}, {"blobs": [None]}):
            self.assertFalse(evaluate_raw_history_proposal(bad_inventory, records, 1))
        self.assertFalse(evaluate_raw_history_proposal(inventory, records[:-1], 1))


class ApprovedSoundtrackWiringTests(unittest.TestCase):
    def test_exact_three_require_both_source_blobs(self):
        from scripts.adjudicate_scan import SOUNDTRACK_BLOB
        self.assertTrue(evaluate(proposed_findings(), PUBLIC_FIXTURE_BLOB,
                                 SOUNDTRACK_BLOB)[0])
        for totp, soundtrack in ((PUBLIC_FIXTURE_BLOB, None),
                                  (PUBLIC_FIXTURE_BLOB, "0" * 40),
                                  ("0" * 40, SOUNDTRACK_BLOB)):
            self.assertFalse(evaluate(proposed_findings(), totp, soundtrack)[0])

    def test_changed_metadata_and_unapproved_fourth_block(self):
        from scripts.adjudicate_scan import SOUNDTRACK_BLOB
        for key, values in {
            "File": ["/source/tests/../tests/soundtracks_support.py",
                     "/source/romarr/auth.py", None],
            "RuleID": ["github-pat", None, []],
            "StartLine": [17, 19, "18", True],
            "EndLine": [19, "18", True, None],
        }.items():
            for value in values:
                with self.subTest(key=key, value=value):
                    records = proposed_findings()
                    records[-1][key] = value
                    self.assertFalse(evaluate(records, PUBLIC_FIXTURE_BLOB,
                                              SOUNDTRACK_BLOB)[0])
        records = proposed_findings()
        self.assertFalse(evaluate(records + [records[-1]], PUBLIC_FIXTURE_BLOB,
                                  SOUNDTRACK_BLOB)[0])

    def test_actual_fixture_hash_changes_when_bytes_change(self):
        import hashlib
        from pathlib import Path
        import tempfile
        from scripts.adjudicate_scan import fixture_blob
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            (root / "tests").mkdir()
            target = root / "tests" / "soundtracks_support.py"
            payload = b"synthetic public fixture bytes\n"
            target.write_bytes(payload)
            expected = hashlib.sha1(b"blob " + str(len(payload)).encode()
                                    + bytes([0]) + payload).hexdigest()
            self.assertEqual(fixture_blob(root, "tests/soundtracks_support.py"), expected)
            target.write_bytes(payload + b"changed\n")
            self.assertNotEqual(fixture_blob(root, "tests/soundtracks_support.py"), expected)

    def test_missing_fixture_is_not_a_blob_match(self):
        from pathlib import Path
        import tempfile
        from scripts.adjudicate_scan import fixture_blob
        with tempfile.TemporaryDirectory() as folder:
            with self.assertRaises(ValueError):
                fixture_blob(Path(folder), "tests/soundtracks_support.py")


class ApprovedPluginDashboardFixtureTests(unittest.TestCase):
    def test_exact_four_findings_require_both_additional_fixture_blobs(self):
        from scripts.adjudicate_scan import (
            PLUGIN_DASHBOARD_BLOB, PLUGIN_DASHBOARD_PATH, SOUNDTRACK_BLOB,
        )
        records = proposed_findings() + [{
            "File": "/source/" + PLUGIN_DASHBOARD_PATH,
            "RuleID": "generic-api-key", "StartLine": 183, "EndLine": 183,
        }]
        self.assertTrue(evaluate(records, PUBLIC_FIXTURE_BLOB, SOUNDTRACK_BLOB,
                                 PLUGIN_DASHBOARD_BLOB)[0])
        self.assertFalse(evaluate(records, PUBLIC_FIXTURE_BLOB,
                                  SOUNDTRACK_BLOB)[0])

    def test_fourth_fixture_metadata_and_identity_are_exact(self):
        from scripts.adjudicate_scan import (
            PLUGIN_DASHBOARD_BLOB, PLUGIN_DASHBOARD_PATH, SOUNDTRACK_BLOB,
        )
        records = proposed_findings() + [{
            "File": "/source/" + PLUGIN_DASHBOARD_PATH,
            "RuleID": "generic-api-key", "StartLine": 183, "EndLine": 183,
        }]
        for key, value in {
            "File": "/source/tests/other.py",
            "RuleID": "github-pat",
            "StartLine": 184,
            "EndLine": 184,
        }.items():
            bad = deepcopy(records)
            bad[-1][key] = value
            self.assertFalse(evaluate(bad, PUBLIC_FIXTURE_BLOB,
                                      SOUNDTRACK_BLOB, PLUGIN_DASHBOARD_BLOB)[0])
        self.assertFalse(evaluate(records, PUBLIC_FIXTURE_BLOB,
                                  SOUNDTRACK_BLOB, "0" * 40)[0])
        self.assertFalse(evaluate(records + [records[-1]], PUBLIC_FIXTURE_BLOB,
                                  SOUNDTRACK_BLOB, PLUGIN_DASHBOARD_BLOB)[0])

if __name__ == "__main__":
    unittest.main()




class ApprovedPluginDashboardFixtureTests(unittest.TestCase):
    def test_exact_four_findings_require_both_additional_fixture_blobs(self):
        from scripts.adjudicate_scan import (
            PLUGIN_DASHBOARD_BLOB, PLUGIN_DASHBOARD_PATH, SOUNDTRACK_BLOB,
        )
        records = proposed_findings() + [{
            "File": "/source/" + PLUGIN_DASHBOARD_PATH,
            "RuleID": "generic-api-key", "StartLine": 183, "EndLine": 183,
        }]
        self.assertTrue(evaluate(records, PUBLIC_FIXTURE_BLOB, SOUNDTRACK_BLOB,
                                 PLUGIN_DASHBOARD_BLOB)[0])
        self.assertFalse(evaluate(records, PUBLIC_FIXTURE_BLOB,
                                  SOUNDTRACK_BLOB)[0])

    def test_fourth_fixture_metadata_and_identity_are_exact(self):
        from scripts.adjudicate_scan import (
            PLUGIN_DASHBOARD_BLOB, PLUGIN_DASHBOARD_PATH, SOUNDTRACK_BLOB,
        )
        records = proposed_findings() + [{
            "File": "/source/" + PLUGIN_DASHBOARD_PATH,
            "RuleID": "generic-api-key", "StartLine": 183, "EndLine": 183,
        }]
        for key, value in {
            "File": "/source/tests/other.py",
            "RuleID": "github-pat",
            "StartLine": 184,
            "EndLine": 184,
        }.items():
            bad = deepcopy(records)
            bad[-1][key] = value
            self.assertFalse(evaluate(bad, PUBLIC_FIXTURE_BLOB,
                                      SOUNDTRACK_BLOB, PLUGIN_DASHBOARD_BLOB)[0])
        self.assertFalse(evaluate(records, PUBLIC_FIXTURE_BLOB,
                                  SOUNDTRACK_BLOB, "0" * 40)[0])
        self.assertFalse(evaluate(records + [records[-1]], PUBLIC_FIXTURE_BLOB,
                                  SOUNDTRACK_BLOB, PLUGIN_DASHBOARD_BLOB)[0])
