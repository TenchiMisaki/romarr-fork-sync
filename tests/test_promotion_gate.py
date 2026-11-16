"""Negative promotion gates; synthetic data only, no GitHub writes."""
import copy
import unittest
from scripts.promotion_gate import PromotionBlocked, REQUIRED_CHECKS, assess_promotion

A = "a" * 40
B = "b" * 40
C = "c" * 40
D = "d" * 40


def good_inputs():
    manifest = {
        "fork_sha": A, "upstream_sha": B, "candidate_sha": C,
        "candidate_tree_sha": D, "disposition": "merge-candidate",
        "upstream_git_rest_disagreement": False,
        "remote_write": False, "promotion_authorized": False,
    }
    live = {
        "fork_repository": "TenchiMisaki/romarr",
        "upstream_repository": "BlizzHacker/romarr",
        "fork_branch": "main", "upstream_branch": "main",
        "fork_sha": A, "upstream_sha": B,
        "candidate_sha": C, "candidate_tree_sha": D,
        "candidate_parents": [A, B], "git_rest_refs_agree": True,
    }
    acceptance = {
        "exact_candidate_sha": C, "exact_candidate_tree_sha": D,
        **{key: "PASS" for key in REQUIRED_CHECKS},
    }
    authorization = {
        "reviewed_policy_published": True,
        "specific_merge_permission": True,
        "publisher_credential_isolated": True,
        "independent_postwrite_readback_available": True,
    }
    return manifest, live, acceptance, authorization


class PromotionGateTests(unittest.TestCase):
    def test_synthetic_all_checks_yield_read_only_plan(self):
        result = assess_promotion(*good_inputs())
        self.assertEqual(result["expected_old_fork_sha"], A)
        self.assertIs(result["write_performed"], False)

    def test_any_missing_check_blocks(self):
        for gate in REQUIRED_CHECKS:
            with self.subTest(gate=gate):
                data = good_inputs()
                data[2][gate] = "NOT TESTED"
                with self.assertRaises(PromotionBlocked):
                    assess_promotion(*data)

    def test_current_source_ref_disagreement_blocks(self):
        data = good_inputs()
        data[0]["upstream_git_rest_disagreement"] = True
        with self.assertRaises(PromotionBlocked):
            assess_promotion(*data)

    def test_remote_disagreement_blocks(self):
        data = good_inputs()
        data[1]["git_rest_refs_agree"] = False
        with self.assertRaises(PromotionBlocked):
            assess_promotion(*data)

    def test_moved_fork_blocks(self):
        data = good_inputs()
        data[1]["fork_sha"] = "e" * 40
        with self.assertRaises(PromotionBlocked):
            assess_promotion(*data)

    def test_moved_upstream_blocks(self):
        data = good_inputs()
        data[1]["upstream_sha"] = "e" * 40
        with self.assertRaises(PromotionBlocked):
            assess_promotion(*data)

    def test_modified_tree_blocks(self):
        data = good_inputs()
        data[1]["candidate_tree_sha"] = "e" * 40
        with self.assertRaises(PromotionBlocked):
            assess_promotion(*data)

    def test_changed_candidate_blocks(self):
        data = good_inputs()
        data[2]["exact_candidate_sha"] = "e" * 40
        with self.assertRaises(PromotionBlocked):
            assess_promotion(*data)

    def test_wrong_parents_block(self):
        data = good_inputs()
        data[1]["candidate_parents"] = [B, A]
        with self.assertRaises(PromotionBlocked):
            assess_promotion(*data)

    def test_unauthorized_merge_blocks(self):
        data = good_inputs()
        data[3]["specific_merge_permission"] = False
        with self.assertRaises(PromotionBlocked):
            assess_promotion(*data)

    def test_protected_policy_unpublished_blocks(self):
        data = good_inputs()
        data[3]["reviewed_policy_published"] = False
        with self.assertRaises(PromotionBlocked):
            assess_promotion(*data)

    def test_candidate_claims_write_permission_blocks(self):
        data = good_inputs()
        data[0]["promotion_authorized"] = True
        with self.assertRaises(PromotionBlocked):
            assess_promotion(*data)

    def test_wrong_repository_blocks(self):
        data = good_inputs()
        data[1]["fork_repository"] = "SomeoneElse/romarr"
        with self.assertRaises(PromotionBlocked):
            assess_promotion(*data)

    def test_bad_sha_blocks(self):
        data = good_inputs()
        data[0]["candidate_sha"] = "bad"
        with self.assertRaises(PromotionBlocked):
            assess_promotion(*data)


if __name__ == "__main__":
    unittest.main()
