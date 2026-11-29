"""Regression tests for the bounded repair and publication decisions."""
from pathlib import Path
import os
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

scripts = Path(__file__).resolve().parents[1] / "scripts"
with patch.object(sys, "path", [str(scripts), *sys.path]):
    import romarr_fork_repair as repair
    import romarr_repair_publish as publish

FORK = "5a162b47b61e0c627864e44a113792d62a8b36a7"
UPSTREAM = "09ea7ae261a33f0d98bcd1f895bfd4941681ff9d"
SYNC = "e0462a4a7cd5559160ef8abf8e56f9eb6caf6ccc"


class Replay(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        source = os.getenv("ROMARR_REPAIR_TEST_REPO")
        if not source:
            raise unittest.SkipTest("archived ROMarr object source was not provided")
        cls.temp = tempfile.TemporaryDirectory()
        cls.addClassCleanup(cls.temp.cleanup)
        cls.repo = Path(cls.temp.name) / "bare"
        subprocess.run(["git", "clone", "--quiet", "--shared", "--bare", source, cls.repo], check=True)

    def test_historical_repair_and_merge_match_reviewed_trees(self):
        result = repair.plan(self.repo, FORK, UPSTREAM, replay_historical_rule=True)
        self.assertEqual(result["status"], "repair-ready")
        self.assertEqual(result["repair_tree_sha"], "9ddeb447e2f6db7b8653de164187df9ed37a9294")
        self.assertEqual(result["sync_tree_sha"], "f93d28aa1c8d32f139bc929451a644840bae2ee3")
        self.assertFalse(result["write_performed"])
        self.assertEqual(result, repair.plan(self.repo, FORK, UPSTREAM, replay_historical_rule=True))

    def test_observer_reports_the_retired_conflict_without_planning_a_repair(self):
        with patch.object(repair, 'git_tips', return_value=(FORK, UPSTREAM)), \
             patch.object(repair, 'fetch_tips'), \
             patch.object(repair, 'repair_commit') as create_repair:
            result = repair.poll(self.repo)
        self.assertEqual(result['status'], 'unrecognized-conflict')
        self.assertFalse(result['write_performed'])
        create_repair.assert_not_called()

    def test_already_synced_fork_is_noop(self):
        self.assertEqual(repair.plan(self.repo, SYNC, UPSTREAM)["status"], "no-conflict")

    def test_different_contents_in_same_conflicting_file_are_held(self):
        old_blob = repair.STAGE_BLOBS[1]
        data = repair.git(self.repo, "cat-file", "blob", old_blob).stdout
        modified = data.replace(b"name: NAS packaging smoke tests", b"name: Different NAS check", 1)
        blob = repair.git(self.repo, "hash-object", "-w", "--stdin", payload=modified).stdout.decode().strip()
        with patch.object(repair, "AFTER", repair.AFTER | {repair.NAS_PATH: blob}):
            changed, _ = repair.repair_commit(self.repo, FORK, UPSTREAM)
        result = repair.plan(self.repo, changed, UPSTREAM, replay_historical_rule=True)
        self.assertEqual(result["status"], "unrecognized-conflict")


class Publication(unittest.TestCase):
    def setUp(self):
        self.branch = "romarr-fork-repair/" + "a" * 40 + "-" + "c" * 40
        self.evidence = {"fork_sha": "a" * 40, "repair_sha": "b" * 40}
        self.pr = {
            "head": {"repo": {"id": publish.REPO_ID}, "ref": self.branch, "sha": "b" * 40},
            "base": {"repo": {"id": publish.REPO_ID}, "ref": "main", "sha": "a" * 40},
            "state": "open", "draft": False, "number": 10,
        }

    def test_app_token_accepts_stateless_installation_token(self):
        installation = {"id": 10, "app_id": 42, "account": {"login": "TenchiMisaki"},
                        "repository_selection": "selected"}
        scope = {"total_count": 1, "repositories": [{"id": publish.REPO_ID}]}
        config = {"app_id": 42, "installation_id": 10}
        with patch.object(publish.subprocess, "run") as run:
            run.return_value.returncode = 0
            run.return_value.stdout = b"signature"
            for token in ("ghs_opaque", "ghs_42_header.payload.signature-with-dash"):
                with patch.object(publish, "request", side_effect=[installation, {"token": token}, scope]):
                    self.assertEqual(publish.app_token(config, Path("unused")), token)
            with patch.object(publish, "request", side_effect=[installation, {"token": "bad\r\nheader"}]):
                with self.assertRaises(repair.Blocked):
                    publish.app_token(config, Path("unused"))

    def test_reuses_one_pr_and_checks_full_record(self):
        with patch.object(publish, "request", side_effect=[[{"number": 10}], self.pr]) as call:
            self.assertEqual(publish.unique_pr(self.branch, self.evidence, "token"), self.pr)
            self.assertEqual(call.call_count, 2)

    def test_duplicate_and_changed_pr_are_held(self):
        for responses in ([[{"number": 10}, {"number": 11}]],
                          [[{"number": 10}], self.pr | {"base": self.pr["base"] | {"sha": "d" * 40}}]):
            with patch.object(publish, "request", side_effect=responses):
                with self.assertRaises(repair.Blocked):
                    publish.unique_pr(self.branch, self.evidence, "token")

    def test_required_checks_missing_or_failed_hold(self):
        with patch.object(publish, "request", return_value={"workflow_runs": [], "total_count": 0}):
            with self.assertRaises(publish.Hold):
                publish.exact_checks(self.pr, "token")

    def test_repeated_write_intent_fails_closed(self):
        with tempfile.TemporaryDirectory() as directory:
            attempt = Path(directory) / "write-attempt"
            publish.claim(attempt)
            with self.assertRaises(repair.Blocked):
                publish.claim(attempt)

    def test_push_hook_refuses_wrong_head_and_multiple_updates(self):
        env = {"DESTINATION": repair.FORK, "CANDIDATE": "b" * 40, "TARGET_REF": repair.REF,
               "EXPECTED_OLD": "a" * 40}
        row = f"{'b' * 40} {'b' * 40} {repair.REF} {'a' * 40}\n"
        for payload, expected in ((row, 0), (row.replace("a" * 40, "c" * 40), 1), (row + row, 1)):
            result = subprocess.run(
                ["/bin/sh", "-c", publish.HOOK, "pre-push", repair.FORK, repair.FORK],
                text=True, input=payload, env=env, check=False,
            )
            self.assertEqual(result.returncode, expected)
