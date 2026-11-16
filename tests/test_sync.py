"""Read-only classification regression checks. No GitHub network or writes."""
import sys
import unittest
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
from sync import SyncBlocked, classify

A = "a" * 40
B = "b" * 40


def comparison(status, ahead, behind, base=A, common=B):
    return {"status": status, "ahead_by": ahead, "behind_by": behind,
            "base_commit": {"sha": base}, "merge_base_commit": {"sha": common}}


class ClassificationTests(unittest.TestCase):
    def test_identical(self):
        self.assertEqual(classify(A, A, comparison("identical", 0, 0, A, A)), "identical")

    def test_behind_only_fast_forward(self):
        self.assertEqual(classify(A, B, comparison("behind", 0, 2)), "fast-forward")

    def test_verified_ahead_only_is_noop(self):
        self.assertEqual(
            classify(A, B, comparison("ahead", 1, 0, A, A)),
            "ahead-noop",
        )

    def test_ahead_with_unsupported_ancestry_is_blocked(self):
        with self.assertRaises(SyncBlocked):
            classify(A, B, comparison("ahead", 1, 0, A, B))

    def test_ahead_with_invalid_counts_is_blocked(self):
        with self.assertRaises(SyncBlocked):
            classify(A, B, comparison("ahead", 1, 1, A, A))

    def test_boolean_compare_count_is_blocked(self):
        with self.assertRaises(SyncBlocked):
            classify(A, B, comparison("ahead", True, 0, A, A))

    def test_diverged_is_blocked(self):
        with self.assertRaises(SyncBlocked):
            classify(A, B, comparison("diverged", 1, 2))

    def test_false_ancestry_is_blocked(self):
        with self.assertRaises(SyncBlocked):
            classify(A, B, comparison("behind", 0, 2, A, "c" * 40))

    def test_stale_compare_is_blocked(self):
        with self.assertRaises(SyncBlocked):
            classify(A, B, comparison("behind", 0, 2, "c" * 40, B))

    def test_ambiguous_status_is_blocked(self):
        with self.assertRaises(SyncBlocked):
            classify(A, B, comparison("identical", 0, 0))

    def test_wrong_sha_is_blocked(self):
        with self.assertRaises(SyncBlocked):
            classify("bad", B, comparison("behind", 0, 2))

    def test_missing_count_is_blocked(self):
        with self.assertRaises(SyncBlocked):
            classify(A, B, comparison("behind", None, 2))


if __name__ == "__main__":
    unittest.main()
