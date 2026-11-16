"""Offline CAS request shape / refusal tests; no GitHub calls."""
import unittest
from scripts.publisher_transaction import plan_expected_head_update, verify_write_result
from scripts.promotion_gate import PromotionBlocked, REQUIRED_CHECKS

A="a"*40; B="b"*40; C="c"*40; D="d"*40
RID="R_kgDOsynthetic"


def state():
    m={"fork_sha":A, "upstream_sha":B, "candidate_sha":C,
       "candidate_tree_sha":D, "disposition":"merge-candidate",
       "upstream_git_rest_disagreement":False,
       "remote_write":False, "promotion_authorized":False}
    l={"fork_repository":"TenchiMisaki/romarr",
       "upstream_repository":"BlizzHacker/romarr",
       "fork_branch":"main","upstream_branch":"main",
       "fork_sha":A,"upstream_sha":B,"candidate_sha":C,
       "candidate_tree_sha":D,"candidate_parents":[A,B],
       "git_rest_refs_agree":True,"target_repo_node_id":RID,
       "target_has_exact_commit":True, "target_commit_parents":[A,B],
       "target_commit_tree":D,"destination_protection_approved":True}
    a={"exact_candidate_sha":C, "exact_candidate_tree_sha":D,
       **{key:"PASS" for key in REQUIRED_CHECKS}}
    auth={"reviewed_policy_published":True,
       "specific_merge_permission":True, "publisher_credential_isolated":True,
       "independent_postwrite_readback_available":True}
    return m,l,a,auth


class CasTests(unittest.TestCase):
    def test_only_expected_head_nonforce_update(self):
        plan=plan_expected_head_update(*state(),RID)
        self.assertIs(plan["write_performed"],False)
        self.assertTrue(plan["postwrite_readback_required"])
        self.assertEqual(plan["variables"]["input"]["refUpdates"],[{
            "name":"refs/heads/main","beforeOid":A,"afterOid":C,"force":False}])

    def test_no_imported_object_blocks(self):
        p=list(state());p[1]["target_has_exact_commit"]=False
        with self.assertRaises(PromotionBlocked):
            plan_expected_head_update(*p,RID)

    def test_wrong_node_blocks(self):
        with self.assertRaises(PromotionBlocked):
            plan_expected_head_update(*state(),"another-id")

    def test_missing_branch_protection_blocks(self):
        p=list(state());p[1]["destination_protection_approved"]=False
        with self.assertRaises(PromotionBlocked):
            plan_expected_head_update(*p,RID)

    def test_changed_tree_blocks(self):
        p=list(state());p[1]["target_commit_tree"]="0"*40
        with self.assertRaises(PromotionBlocked):
            plan_expected_head_update(*p,RID)

    def test_changed_parents_blocks(self):
        p=list(state());p[1]["target_commit_parents"]=[B,A]
        with self.assertRaises(PromotionBlocked):
            plan_expected_head_update(*p,RID)

    def test_unapproved_policy_blocks(self):
        p=list(state());p[3]["reviewed_policy_published"]=False
        with self.assertRaises(PromotionBlocked):
            plan_expected_head_update(*p,RID)

    def test_source_disagreement_blocks(self):
        p=list(state());p[0]["upstream_git_rest_disagreement"]=True
        with self.assertRaises(PromotionBlocked):
            plan_expected_head_update(*p,RID)

    def test_postwrite_success_requires_readback(self):
        plan=plan_expected_head_update(*state(),RID)
        result=verify_write_result(plan,{"data":{"updateRefs":{}}},C,
            {"sha":C,"parents":[A,B],"upstream_sha":B})
        self.assertTrue(result["write_verified"])

    def test_write_error_blocks(self):
        plan=plan_expected_head_update(*state(),RID)
        with self.assertRaises(PromotionBlocked):
            verify_write_result(plan,{"errors":[{"message":"conflict"}]},A,
                {"sha":C,"parents":[A,B],"upstream_sha":B})

    def test_stale_readback_blocks(self):
        plan=plan_expected_head_update(*state(),RID)
        with self.assertRaises(PromotionBlocked):
            verify_write_result(plan,{"data":{"updateRefs":{}}},A,
                {"sha":C,"parents":[A,B],"upstream_sha":B})

    def test_no_graphql_response_blocks(self):
        plan=plan_expected_head_update(*state(),RID)
        with self.assertRaises(PromotionBlocked):
            verify_write_result(plan,None,C,
                {"sha":C,"parents":[A,B],"upstream_sha":B})

    def test_missing_second_parent_blocks(self):
        plan=plan_expected_head_update(*state(),RID)
        with self.assertRaises(PromotionBlocked):
            verify_write_result(plan,{"data":{"updateRefs":{}}},C,
                {"sha":C,"parents":[A],"upstream_sha":B})


if __name__=="__main__":
    unittest.main()
