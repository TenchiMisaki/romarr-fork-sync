"""Check credential separation and transfer bounds using synthetic responses."""
from email.message import Message
import io
from pathlib import Path
import tempfile
import unittest
from unittest.mock import Mock, patch
from urllib.error import HTTPError

from scripts.acceptance_receipts import AcceptanceReceiptBlocked
from scripts.read_candidate_artifact import (
    PUBLIC_GIT_SOURCES, PUBLIC_SOURCES, download_artifact, read_public_git_main,
    verify_current_candidate, verify_current_sources, verify_public_source_agreement,
)


class ArtifactDownloadTests(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.destination = Path(directory.name) / "candidate.zip"

    def _opener(self, location, body):
        headers = Message()
        headers["Location"] = location
        redirect = HTTPError("https://api.github.com", 302, "Found", headers, io.BytesIO())
        response = io.BytesIO(body)
        response.status = 200
        return Mock(open=Mock(side_effect=[redirect, response]))

    def test_storage_download_never_receives_github_credential(self):
        opener = self._opener("https://testblob.blob.core.windows.net/artifact/zip?sig=fixture", b"zip")
        with patch("urllib.request.build_opener", return_value=opener):
            returned = download_artifact(123, 3, self.destination, "synthetic-read-token")
        first, second = [call.args[0] for call in opener.open.call_args_list]
        self.assertEqual(first.host, "api.github.com")
        self.assertEqual(first.get_header("Authorization"), "Bearer synthetic-read-token")
        self.assertEqual(second.host, "testblob.blob.core.windows.net")
        self.assertIsNone(second.get_header("Authorization"))
        self.assertEqual(returned.read_bytes(), b"zip")

    def test_redirect_to_unapproved_destination_is_blocked(self):
        opener = self._opener("https://testblob.blob.core.windows.net@example.invalid/artifact?sig=fixture", b"zip")
        with patch("urllib.request.build_opener", return_value=opener):
            with self.assertRaisesRegex(AcceptanceReceiptBlocked, "Unapproved artifact storage redirect"):
                download_artifact(123, 3, self.destination, "synthetic-read-token")
        self.assertEqual(opener.open.call_count, 1)
        self.assertFalse(self.destination.exists())

    def test_incomplete_or_oversized_archive_is_blocked(self):
        for body, message in ((b"zi", "ended before"), (b"zips", "exceeds")):
            with self.subTest(body=body):
                opener = self._opener("https://testblob.blob.core.windows.net/artifact/zip?sig=fixture", body)
                with patch("urllib.request.build_opener", return_value=opener):
                    with self.assertRaisesRegex(AcceptanceReceiptBlocked, message):
                        download_artifact(123, 3, self.destination, "synthetic-read-token")
                self.destination.unlink()


class CurrentCandidateTests(unittest.TestCase):
    def setUp(self):
        self.expected = {"fork_sha": "a" * 40, "upstream_sha": "b" * 40}
        self.records = {}
        for key, root in PUBLIC_SOURCES.items():
            sha = self.expected[key]
            self.records[root + "/git/ref/heads/main"] = {
                "ref": "refs/heads/main", "url": root + "/git/refs/heads/main",
                "object": {"sha": sha, "type": "commit", "url": root + "/git/commits/" + sha},
            }

    def _read(self, request):
        self.assertIsNone(request.get_header("Authorization"))
        self.assertEqual(request.get_header("Cache-control"), "no-cache")
        return self.records[request.full_url]

    def test_matches_only_the_two_public_main_refs(self):
        verify_current_sources(self.expected, self._read)
        upstream = PUBLIC_SOURCES["upstream_sha"]
        record = self.records[upstream + "/git/ref/heads/main"]
        record["url"] = PUBLIC_SOURCES["fork_sha"] + "/git/refs/heads/main"
        with self.assertRaisesRegex(AcceptanceReceiptBlocked, "ref identity mismatch: upstream_sha"):
            verify_current_sources(self.expected, self._read)

    def test_ref_moves_while_artifact_is_being_verified(self):
        def collect():
            fork = PUBLIC_SOURCES["fork_sha"]
            record = self.records[fork + "/git/ref/heads/main"]
            sha = "c" * 40
            record["object"].update(sha=sha, url=fork + "/git/commits/" + sha)
            return {"candidate_and_artifacts_independently_verified": True}

        with self.assertRaisesRegex(AcceptanceReceiptBlocked, "candidate is stale: fork_sha"):
            verify_current_candidate(self.expected, collect, lambda expected: verify_current_sources(expected, self._read))

    def test_stale_at_preflight_skips_artifact_collection(self):
        check = Mock(side_effect=AcceptanceReceiptBlocked("stale"))
        collect = Mock()
        with self.assertRaises(AcceptanceReceiptBlocked):
            verify_current_candidate(self.expected, collect, check)
        collect.assert_not_called()

    def test_git_and_rest_must_agree_on_each_public_tip(self):
        tips = {remote: self.expected[key] for key, remote in PUBLIC_GIT_SOURCES.items()}
        verify_public_source_agreement(self.expected, self._read, tips.__getitem__)
        tips[PUBLIC_GIT_SOURCES["upstream_sha"]] = "c" * 40
        with self.assertRaisesRegex(AcceptanceReceiptBlocked, "Git and REST tips disagree: upstream_sha"):
            verify_public_source_agreement(self.expected, self._read, tips.__getitem__)

    def test_git_lookup_has_no_inherited_auth_and_checks_exact_branch(self):
        remote = PUBLIC_GIT_SOURCES["fork_sha"]
        with patch("subprocess.run") as git:
            git.return_value.returncode = 0
            git.return_value.stdout = self.expected["fork_sha"] + "\trefs/heads/main\n"
            self.assertEqual(read_public_git_main(remote), self.expected["fork_sha"])
            self.assertEqual(git.call_args.kwargs["env"]["GIT_TERMINAL_PROMPT"], "0")
            self.assertNotIn("GH_TOKEN", git.call_args.kwargs["env"])
            git.return_value.stdout += self.expected["fork_sha"] + "\trefs/heads/main-extra\n"
            with self.assertRaises(AcceptanceReceiptBlocked):
                read_public_git_main(remote)
