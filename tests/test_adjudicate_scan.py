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

if __name__ == "__main__":
    unittest.main()
