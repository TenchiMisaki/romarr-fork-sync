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

    def test_narrow_automated_upstream_review_allowed_only_with_all_gates(self):
        manifest, live, acceptance, authorization = good_inputs()
        acceptance["manual_privacy_review"] = "NOT TESTED"
        authorization["automated_upstream_exception_published"] = True
        live["exact_official_public_upstream_provenance"] = True
        live["no_new_unreviewed_fork_authored_content"] = True
        live["unexpected_sensitive_paths_or_permissions"] = False
        for field in ("automated_privacy_path_review", "public_origin_commit_graph",
                      "full_outgoing_payload_review", "security_exception_identity"):
            acceptance[field] = "PASS"
        self.assertFalse(assess_promotion(manifest, live, acceptance, authorization)["write_performed"])

    def test_unpublished_exception_blocks(self):
        values = good_inputs()
        values[2]["manual_privacy_review"] = "NOT TESTED"
        values[3]["automated_upstream_exception_published"] = False
        with self.assertRaises(PromotionBlocked):
            assess_promotion(*values)

    def test_automated_route_blocks_missing_origin(self):
        values = self._automatic_case()
        values[1]["exact_official_public_upstream_provenance"] = False
        with self.assertRaises(PromotionBlocked):
            assess_promotion(*values)

    def test_automated_route_blocks_new_fork_content(self):
        values = self._automatic_case()
        values[1]["no_new_unreviewed_fork_authored_content"] = False
        with self.assertRaises(PromotionBlocked):
            assess_promotion(*values)

    def test_automated_route_blocks_sensitive_paths(self):
        values = self._automatic_case()
        values[1]["unexpected_sensitive_paths_or_permissions"] = True
        with self.assertRaises(PromotionBlocked):
            assess_promotion(*values)

    def test_automated_route_blocks_missing_each_scan(self):
        for field in ("automated_privacy_path_review", "public_origin_commit_graph",
                      "full_outgoing_payload_review", "security_exception_identity"):
            with self.subTest(field=field):
                values = self._automatic_case()
                values[2][field] = "NOT TESTED"
                with self.assertRaises(PromotionBlocked):
                    assess_promotion(*values)

    def test_automated_route_still_blocks_git_rest_mismatch(self):
        values = self._automatic_case()
        values[0]["upstream_git_rest_disagreement"] = True
        with self.assertRaises(PromotionBlocked):
            assess_promotion(*values)

    def test_manual_route_remains_accepted_without_exception(self):
        values = good_inputs()
        self.assertFalse(values[3].get("automated_upstream_exception_published", False))
        self.assertFalse(assess_promotion(*values)["write_performed"])

    @staticmethod
    def _automatic_case():
        values = good_inputs()
        values[2]["manual_privacy_review"] = "NOT TESTED"
        values[3]["automated_upstream_exception_published"] = True
        values[1]["exact_official_public_upstream_provenance"] = True
        values[1]["no_new_unreviewed_fork_authored_content"] = True
        values[1]["unexpected_sensitive_paths_or_permissions"] = False
        for field in ("automated_privacy_path_review", "public_origin_commit_graph",
                      "full_outgoing_payload_review", "security_exception_identity"):
            values[2][field] = "PASS"
        return values


if __name__ == "__main__":
    unittest.main()
