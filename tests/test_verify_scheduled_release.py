"""Verify that scheduled candidate identity stays bound to its exact run."""
from hashlib import sha256
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import Mock, patch
from zipfile import ZipFile

from scripts.acceptance_receipts import AcceptanceReceiptBlocked, REPOSITORY
from scripts.branch_rules_readback import BranchRulesBlocked
from scripts.candidate_artifact_evidence import EXACT_IDENTITIES
from scripts.verify_scheduled_release import MARKER_FILE, read_destination_rules, verify_scheduled_release
from test_acceptance_receipts import HEAD
from test_main_candidate_run import records


class ScheduledReleaseTests(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.path = Path(directory.name) / "marker.zip"
        self.run_id, self.responses = records("schedule")
        self.run_path = f"/actions/runs/{self.run_id}"
        run = self.responses[self.run_path]
        for key in ("repository", "head_repository"):
            run[key]["id"] = 1234
        run.update(run_started_at="2026-11-27T13:00:00Z", updated_at="2026-11-27T13:30:00Z")
        self.expected = {key: character * 40 for key, character in zip(EXACT_IDENTITIES, "bcde")}
        self.read_zip = Mock(return_value=self.path)

    def marker(self, identity_run):
        with ZipFile(self.path, "w") as archive:
            archive.writestr(MARKER_FILE, json.dumps({**self.expected, "run_id": identity_run,
                                                    "attempt": 1, "controller_sha": HEAD}))
        raw = self.path.read_bytes()
        self.responses[f"{self.run_path}/artifacts?per_page=100"] = {"total_count": 1, "artifacts": [{
            "id": 4321, "name": "romarr-release-identity-1", "expired": False,
            "size_in_bytes": len(raw), "digest": "sha256:" + sha256(raw).hexdigest(),
            "created_at": "2026-11-27T13:10:00Z",
            "archive_download_url": f"https://api.github.com/repos/{REPOSITORY}/actions/artifacts/4321/zip",
            "workflow_run": {"id": self.run_id, "repository_id": 1234, "head_repository_id": 1234,
                             "head_branch": "main", "head_sha": HEAD},
        }]}

    def test_reads_verified_identity_before_release_trial(self):
        self.marker(self.run_id)
        read = self.responses.__getitem__
        with patch("scripts.verify_scheduled_release.collect_candidate_artifact", return_value={}) as collect:
            verify_scheduled_release(self.run_id, HEAD, read, self.read_zip, lambda expected, verify: verify())
        collect.assert_called_once_with(self.run_id, HEAD, self.expected, read, self.read_zip, release_trial=True)

    def test_rejects_identity_from_a_different_run(self):
        self.marker(self.run_id + 1)
        with self.assertRaisesRegex(AcceptanceReceiptBlocked, "Identity does not match"):
            verify_scheduled_release(self.run_id, HEAD, self.responses.__getitem__, self.read_zip)

    def test_manual_run_and_skipped_candidate_do_not_download(self):
        run = self.responses[self.run_path]
        run["event"] = "workflow_dispatch"
        with self.assertRaisesRegex(AcceptanceReceiptBlocked, "scheduled scope"):
            verify_scheduled_release(self.run_id, HEAD, self.responses.__getitem__, self.read_zip)
        run["event"] = "schedule"
        envelope = self.responses[f"{self.run_path}/attempts/1/jobs?per_page=100"]
        next(job for job in envelope["jobs"] if job["name"] == "candidate")["conclusion"] = "skipped"
        result = verify_scheduled_release(self.run_id, HEAD, self.responses.__getitem__, self.read_zip)
        self.assertEqual(result["candidate_status"], "SKIPPED")
        self.read_zip.assert_not_called()

    def test_destination_requires_expected_main_and_effective_rules(self):
        root = "https://api.github.com/repos/TenchiMisaki/romarr"
        rules_path = root + "/rules/branches/main?per_page=100"
        responses = {
            root: {"full_name": "TenchiMisaki/romarr", "default_branch": "main", "private": False,
                   "fork": True, "parent": {"full_name": "BlizzHacker/romarr"}},
            root + "/branches/main": {"name": "main", "protected": True,
                "commit": {"sha": HEAD}, "protection": {"enabled": False, "required_status_checks": {
                    "enforcement_level": "off", "contexts": [], "checks": [],
                }}},
            rules_path: [{"ruleset_source": "TenchiMisaki/romarr", "ruleset_source_type": "Repository",
                          "ruleset_id": 27294472, "type": rule} for rule in ("deletion", "non_fast_forward")],
        }

        def read(request, expected_type=dict):
            self.assertIsNone(request.get_header("Authorization"))
            response = responses[request.full_url]
            self.assertIsInstance(response, expected_type)
            return response

        self.assertTrue(read_destination_rules(HEAD, read)["effective_fork_branch_rules_match_trial"])
        responses[rules_path].append({"type": "required_status_checks"})
        with self.assertRaisesRegex(BranchRulesBlocked, "rule inventory changed"):
            read_destination_rules(HEAD, read)
