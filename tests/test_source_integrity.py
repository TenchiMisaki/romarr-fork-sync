"""Local source-integrity input tests (no GitHub network or writes)."""
import unittest
from scripts.source_integrity import SourceMismatch, verify_git_rest_ref

A = "a" * 40
B = "b" * 40

class SourceIntegrityTests(unittest.TestCase):
    def test_agree_upstream(self):
        self.assertEqual(verify_git_rest_ref("BlizzHacker/romarr", A, "refs/heads/main", A), A)

    def test_agree_fork(self):
        self.assertEqual(verify_git_rest_ref("TenchiMisaki/romarr", A, "refs/heads/main", A), A)

    def test_disagreement_blocks(self):
        with self.assertRaises(SourceMismatch):
            verify_git_rest_ref("BlizzHacker/romarr", A, "refs/heads/main", B)

    def test_wrong_ref_blocks(self):
        with self.assertRaises(SourceMismatch):
            verify_git_rest_ref("BlizzHacker/romarr", A, "refs/heads/testing", A)

    def test_wrong_repo_blocks(self):
        with self.assertRaises(SourceMismatch):
            verify_git_rest_ref("Other/romarr", A, "refs/heads/main", A)

    def test_non_sha_blocks(self):
        with self.assertRaises(SourceMismatch):
            verify_git_rest_ref("BlizzHacker/romarr", "bad", "refs/heads/main", A)

    def test_missing_rest_ref_blocks(self):
        with self.assertRaises(SourceMismatch):
            verify_git_rest_ref("BlizzHacker/romarr", A, "refs/heads/main", None)

    def test_case_mutation_blocks(self):
        with self.assertRaises(SourceMismatch):
            verify_git_rest_ref("BlizzHacker/romarr", A.upper(), "refs/heads/main", A)

if __name__ == "__main__":
    unittest.main()
