"""Exercise run/artifact binding with a real Git bundle and synthetic API data."""
from hashlib import sha256
import json
from pathlib import Path
import tempfile
import unittest
from zipfile import ZipFile

from scripts.acceptance_receipts import AcceptanceReceiptBlocked, REPOSITORY
from scripts.candidate_artifact_evidence import (
    ARTIFACT, BUNDLE, EXACT_IDENTITIES, MEMBER_LIMITS, RECEIPT, SOURCE, collect_candidate_artifact,
)
from scripts.verified_git_bundle import create_bundle
from test_acceptance_receipts import HEAD
from test_main_candidate_run import records
from test_verified_git_bundle import build_case


class CandidateArtifactEvidenceTests(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        root = Path(directory.name)
        repo, receipt_path, bundle_path = build_case(root)
        receipt = create_bundle(repo, receipt_path, bundle_path)
        source = b"fixture source archive bytes"
        receipt["archive_sha256"] = sha256(source).hexdigest()
        self.expected = {key: receipt[key] for key in EXACT_IDENTITIES}
        self.zip_path = root / "artifact.zip"
        with ZipFile(self.zip_path, "w") as archive:
            archive.writestr(RECEIPT, json.dumps(receipt))
            archive.write(bundle_path, BUNDLE)
            archive.writestr(SOURCE, source)
            for name in MEMBER_LIMITS:
                if name.startswith("romarr-v2-trusted/"):
                    archive.writestr(name, b"fixture; must never be executed")
        self.run_id, self.responses = records("workflow_dispatch")
        self.run_path = f"/actions/runs/{self.run_id}"
        run = self.responses[self.run_path]
        for key in ("repository", "head_repository"):
            run[key]["id"] = 1234
        run.update(run_started_at="2026-11-27T13:00:00Z", updated_at="2026-11-27T13:30:00Z")
        self.artifact = {
            "id": 4321, "name": ARTIFACT, "expired": False,
            "created_at": "2026-11-27T13:10:00Z",
            "archive_download_url": f"https://api.github.com/repos/{REPOSITORY}/actions/artifacts/4321/zip",
            "workflow_run": {
                "id": self.run_id, "repository_id": 1234, "head_repository_id": 1234,
                "head_branch": "main", "head_sha": HEAD,
            },
        }
        self._refresh_digest()
        self.responses[f"{self.run_path}/artifacts?per_page=100"] = {
            "total_count": 1, "artifacts": [self.artifact],
        }
        self.downloads = []

    def _refresh_digest(self):
        payload = self.zip_path.read_bytes()
        self.artifact.update(size_in_bytes=len(payload), digest="sha256:" + sha256(payload).hexdigest())

    def _download(self, artifact_id, size):
        self.downloads.append(artifact_id)
        self.assertEqual(size, self.zip_path.stat().st_size)
        return self.zip_path

    def _collect(self):
        return collect_candidate_artifact(
            self.run_id, HEAD, self.expected, self.responses.__getitem__, self._download,
        )

    def test_exact_object_from_verified_zip(self):
        result = self._collect()
        self.assertEqual(result["candidate_sha"], self.expected["candidate_sha"])
        self.assertEqual(self.downloads, [4321])
        self.assertTrue(result["candidate_and_artifacts_independently_verified"])
        self.assertFalse(result["publisher_authorized"])

    def test_changed_zip_and_mismatched_expected_commit_are_rejected(self):
        original = self.artifact["digest"]
        self.artifact["digest"] = "sha256:" + "0" * 64
        with self.assertRaisesRegex(AcceptanceReceiptBlocked, "GitHub artifact digest"):
            self._collect()
        self.artifact["digest"] = original
        self.expected["candidate_sha"] = "f" * 40
        with self.assertRaisesRegex(AcceptanceReceiptBlocked, "exact Git object verification failed"):
            self._collect()

    def test_artifact_from_another_run_is_rejected_before_download(self):
        self.artifact["workflow_run"]["id"] += 1
        with self.assertRaisesRegex(AcceptanceReceiptBlocked, "Artifact repository, run or controller head"):
            self._collect()
        self.assertFalse(self.downloads)

    def test_unexpected_zip_member_is_rejected(self):
        with ZipFile(self.zip_path, "a") as archive:
            archive.writestr("../escape", b"unsafe path")
        self._refresh_digest()
        with self.assertRaisesRegex(AcceptanceReceiptBlocked, "Unexpected or duplicate candidate ZIP members"):
            self._collect()

    def test_unbound_rerun_artifact_is_rejected_before_download(self):
        run = self.responses[self.run_path]
        jobs = self.responses.pop(f"{self.run_path}/attempts/1/jobs?per_page=100")
        run["run_attempt"] = 2
        for job in jobs["jobs"]:
            job["run_attempt"] = 2
        self.responses[f"{self.run_path}/attempts/2/jobs?per_page=100"] = jobs
        with self.assertRaisesRegex(AcceptanceReceiptBlocked, "cannot be attributed to a rerun attempt"):
            self._collect()
        self.assertFalse(self.downloads)
