"""Failure-closed decision tests for the private ROMarr sync redesign."""
import unittest
from scripts.merge_policy import UnsafeSync, classify

U = "a" * 40
F = "b" * 40
C = "c" * 40


def comparison(status, ahead, behind, common, base=U):
    return {
        "status": status,
        "ahead_by": ahead,
        "behind_by": behind,
        "base_commit": {"sha": base},
        "merge_base_commit": {"sha": common},
    }


class TestMergePolicy(unittest.TestCase):
    def test_identical(self):
        self.assertEqual(classify(U, U, comparison("identical", 0, 0, U)), "identical")

    def test_behind_only(self):
        self.assertEqual(classify(U, F, comparison("behind", 0, 3, F)), "fast-forward")

    def test_ahead_only_is_not_a_failure(self):
        self.assertEqual(classify(U, F, comparison("ahead", 2, 0, U)), "ahead-noop")

    def test_diverged_prepares_not_promotes(self):
        self.assertEqual(classify(U, F, comparison("diverged", 2, 1, C)), "merge-candidate")

    def test_false_fast_forward_ancestry(self):
        with self.assertRaises(UnsafeSync):
            classify(U, F, comparison("behind", 0, 3, C))

    def test_false_ahead_ancestry(self):
        with self.assertRaises(UnsafeSync):
            classify(U, F, comparison("ahead", 2, 0, C))

    def test_diverged_with_tip_as_merge_base(self):
        with self.assertRaises(UnsafeSync):
            classify(U, F, comparison("diverged", 2, 1, U))

    def test_invalid_sha(self):
        with self.assertRaises(UnsafeSync):
            classify("not-sha", F, comparison("ahead", 2, 0, U))

    def test_stale_comparison(self):
        with self.assertRaises(UnsafeSync):
            classify(U, F, comparison("ahead", 2, 0, U, F))

    def test_equal_heads_misreported(self):
        with self.assertRaises(UnsafeSync):
            classify(U, U, comparison("ahead", 1, 0, U))

    def test_boolean_count_rejected(self):
        with self.assertRaises(UnsafeSync):
            classify(U, F, comparison("ahead", True, 0, U))

    def test_missing_common_base(self):
        with self.assertRaises(UnsafeSync):
            classify(U, F, {"status": "ahead", "ahead_by": 1, "behind_by": 0, "base_commit": {"sha": U}})

    def test_negative_count(self):
        with self.assertRaises(UnsafeSync):
            classify(U, F, comparison("ahead", -1, 0, U))

    def test_unknown_status(self):
        with self.assertRaises(UnsafeSync):
            classify(U, F, comparison("indeterminate", 1, 2, C))

    def test_none_comparison(self):
        with self.assertRaises(UnsafeSync):
            classify(U, F, None)


if __name__ == "__main__":
    unittest.main()
