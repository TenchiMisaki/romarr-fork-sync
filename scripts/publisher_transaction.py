"""Exact-head GitHub publication transaction contract (NO NETWORK OR WRITES).

Build only a GraphQL updateRefs request after independent evidence collection.
This function does not import objects, authenticate, query GitHub, or publish.
The trusted publisher must make the exact verified commit object available in
the fork first, independently verify it there and revalidate live policy gates.
"""
import re
from scripts.promotion_gate import assess_promotion, PromotionBlocked

SHA = re.compile(r"^[0-9a-f]{40}$")
TARGET = "refs/heads/main"
MUTATION = """mutation PromoteExactMerge($input: UpdateRefsInput!) {
  updateRefs(input: $input) { clientMutationId }
}"""


def plan_expected_head_update(manifest, live, acceptance, authorization, repository_id):
    """Create a non-force single-ref CAS request without performing any action.

    No unverified caller may substitute a GitHub repository node id or claim
    the merge object is already present at the destination.
    """
    allowed = assess_promotion(manifest, live, acceptance, authorization)
    if not isinstance(repository_id, str) or not repository_id.strip() or len(repository_id)>256:
        raise PromotionBlocked("Missing validated target repository node ID")
    if live.get("target_repo_node_id") != repository_id:
        raise PromotionBlocked("Repository node identity not independently matched")
    if live.get("target_has_exact_commit") is not True:
        raise PromotionBlocked("Exact Git commit has not been safely imported to target")
    if live.get("target_commit_parents") != [manifest["fork_sha"], manifest["upstream_sha"]]:
        raise PromotionBlocked("Destination commit parents differ")
    if live.get("target_commit_tree") != manifest["candidate_tree_sha"]:
        raise PromotionBlocked("Destination commit source tree differs")
    if live.get("destination_protection_approved") is not True:
        raise PromotionBlocked("Branch protection/required checks not cleared")
    return {
        "query": MUTATION,
        "variables": {
            "input": {
                "repositoryId": repository_id,
                "refUpdates": [{
                    "name": TARGET,
                    "beforeOid": allowed["expected_old_fork_sha"],
                    "afterOid": allowed["candidate_sha"],
                    "force": False,
                }],
            },
        },
        "write_performed": False,
        "expected_upstream_parent": manifest["upstream_sha"],
        "expected_tree": manifest["candidate_tree_sha"],
        "postwrite_readback_required": True,
    }


def verify_write_result(plan, graphql_result, observed_ref, observed_target_commit):
    """Interpret trusted publisher response + independent API readback.

    On inconclusive write errors, DO NOT retry blindly. A separate readback
    must distinguish "committed" from "not applied" before any recovery action.
    """
    request = plan.get("variables", {}).get("input", {}).get("refUpdates", [])
    if len(request)!=1 or request[0].get("name") != TARGET or request[0].get("force") is not False:
        raise PromotionBlocked("Invalid publication request identity")
    target = request[0].get("afterOid")
    if not isinstance(target, str) or not SHA.fullmatch(target):
        raise PromotionBlocked("Malformed publication SHA")
    if not isinstance(graphql_result, dict) or graphql_result.get("errors"):
        raise PromotionBlocked("Publication outcome unverified; reconcile via independent readback")
    response = graphql_result.get("data")
    if not isinstance(response, dict) or not isinstance(response.get("updateRefs"), dict):
        raise PromotionBlocked("Unexpected GraphQL publication response")
    if observed_ref != target:
        raise PromotionBlocked("Independent branch ref readback does not match publication")
    if not isinstance(observed_target_commit, dict):
        raise PromotionBlocked("Missing destination commit readback")
    if observed_target_commit.get("sha") != target:
        raise PromotionBlocked("Destination commit SHA mismatch")
    if observed_target_commit.get("parents") != [
        request[0]["beforeOid"], plan.get("expected_upstream_parent")
    ]:
        raise PromotionBlocked("Destination exact two-parent order mismatch")
    if observed_target_commit.get("tree") != plan.get("expected_tree"):
        raise PromotionBlocked("Destination Git tree does not match tested tree")
    return {"verified_head": target, "readback": "PASS", "write_verified": True}
