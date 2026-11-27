"""Exercise scheduled selection and the owner-approved publish boundary offline."""
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import Mock, patch

from scripts.acceptance_receipts import AcceptanceReceiptBlocked, WORKFLOW_PATH
from scripts.promotion_gate import AUTOMATED_RELEASE_POLICY, PromotionBlocked, assess_promotion
from scripts.run_release_publisher import latest_scheduled_run, load_policy, publish_candidate
from scripts.verified_git_bundle import open_verified_bundle
from test_release_trial import build_release_bundle
from test_verified_git_bundle import run

HEAD = "a" * 40
FORK = "b" * 40
UPSTREAM = "c" * 40


class ReleasePublisherTests(unittest.TestCase):
    def test_verified_bundle_reaches_existing_promotion_gate_under_explicit_policy(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            bundle, receipt_file, expected = build_release_bundle(root)
            state = root / "state"
            state.mkdir(mode=0o700)
            with open_verified_bundle(bundle, receipt_file, expected=expected, release_trial=True) as (repo, receipt):
                upstream, fork, tree = (receipt[key] for key in ("upstream_sha", "fork_sha", "candidate_tree_sha"))
                candidate = run(repo, "-c", "user.name=ROMarr Reconciliation Candidate",
                                "-c", "user.email=reconciliation@users.noreply.github.com",
                                "commit-tree", tree, "-p", fork, "-p", upstream, "-m", f"Merge commit '{upstream}' into HEAD")
                receipt.update(candidate_sha=candidate, resolution_id="git-clean-merge", upstream_git_rest_disagreement=False)
                proof = {**receipt, "run_id": 11, "controller_sha": HEAD, "metadata_consistent": True,
                         "candidate_and_artifacts_independently_verified": True,
                         "public_git_rest_refs_matched_before_and_after": True,
                         "effective_fork_branch_rules_match_trial": True}
                read = Mock(return_value={"ref": "refs/heads/main", "object": {"sha": HEAD, "type": "commit"}})

                def fake_push(_, manifest, live, acceptance, authorization, token):
                    return assess_promotion(manifest, live, acceptance, authorization)

                result = publish_candidate(repo, receipt, proof, AUTOMATED_RELEASE_POLICY, read, state, "fixture", fake_push)
                self.assertEqual(result["candidate_sha"], candidate)
                self.assertFalse(result["write_performed"])

    def test_cache_hit_can_reuse_last_verified_candidate_but_failure_blocks(self):
        runs = [dict(id=run, path=WORKFLOW_PATH, head_branch="main", head_sha=HEAD, event="schedule",
                     status="completed", conclusion="success") for run in (12, 11)]
        responses = {
            "/actions/runs?branch=main&event=schedule&per_page=30": {"workflow_runs": runs},
            "/actions/runs/12/artifacts?per_page=100": {"total_count": 0, "artifacts": []},
            "/actions/runs/11/artifacts?per_page=100": {"total_count": 1, "artifacts": [
                {"name": "romarr-release-identity-1", "expired": False},
            ]},
        }
        self.assertEqual(latest_scheduled_run(responses.__getitem__, HEAD), 11)
        runs[0]["conclusion"] = "failure"
        with self.assertRaisesRegex(AcceptanceReceiptBlocked, "did not succeed"):
            latest_scheduled_run(responses.__getitem__, HEAD)

    def test_policy_requires_exact_controller_and_private_file(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "policy.json"
            path.write_text(json.dumps({"policy": AUTOMATED_RELEASE_POLICY, "controller": HEAD,
                                       "destination": "TenchiMisaki/romarr:main"}))
            path.chmod(0o600)
            self.assertEqual(load_policy(path, HEAD), AUTOMATED_RELEASE_POLICY)
            with self.assertRaisesRegex(PromotionBlocked, "No local opt-in"):
                load_policy(path, UPSTREAM)
            path.chmod(0o644)
            with self.assertRaisesRegex(PromotionBlocked, "owner-only"):
                load_policy(path, HEAD)

    def test_durable_attempt_record_prevents_retry_across_candidate_rebuilds(self):
        receipt = {"fork_sha": FORK, "upstream_sha": UPSTREAM, "candidate_sha": "d" * 40,
                   "candidate_tree_sha": "e" * 40, "release_version_only_eligible": True}
        proof = {**receipt, "run_id": 11, "controller_sha": HEAD, "metadata_consistent": True,
                 "candidate_and_artifacts_independently_verified": True,
                 "public_git_rest_refs_matched_before_and_after": True,
                 "effective_fork_branch_rules_match_trial": True}
        read = Mock(return_value={"ref": "refs/heads/main", "object": {"sha": HEAD, "type": "commit"}})
        push = Mock(side_effect=PromotionBlocked("uncertain write"))
        with tempfile.TemporaryDirectory() as directory, patch("scripts.run_release_publisher.verify_outgoing_metadata"):
            state = Path(directory)
            with self.assertRaisesRegex(PromotionBlocked, "uncertain write"):
                publish_candidate(state, receipt, proof, AUTOMATED_RELEASE_POLICY, read, state, "fixture", push)
            proof["candidate_sha"] = receipt["candidate_sha"] = "f" * 40
            with self.assertRaisesRegex(PromotionBlocked, "recorded publish attempt"):
                publish_candidate(state, receipt, proof, AUTOMATED_RELEASE_POLICY, read, state, "fixture", push)
        push.assert_called_once()
