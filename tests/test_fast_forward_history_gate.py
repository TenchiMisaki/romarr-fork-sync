"""Isolated synthetic Git fixtures for the non-publishing FF history inventory."""
import os
from pathlib import Path
import subprocess
import tempfile
import unittest
from unittest import mock

from scripts.fast_forward_history_gate import HistoryGateBlocked, inventory
from scripts import materialize_history_blobs


class ReadonlyFastForwardInventoryTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.repo = Path(temporary.name) / "source"
        self.repo.mkdir()
        self.git("init", "-q", "-b", "main")
        self.git("config", "user.name", "Synthetic Test")
        self.git("config", "user.email", "fixture@example.invalid")
        self.write("README.md", "baseline public content\n")
        self.before = self.commit("baseline")

    def git(self, *args):
        env = {
            "PATH": os.environ.get("PATH", ""),
            "HOME": "/nonexistent",
            "GIT_CONFIG_NOSYSTEM": "1",
            "GIT_CONFIG_GLOBAL": "/dev/null",
            "GIT_TERMINAL_PROMPT": "0",
            "GIT_NO_LAZY_FETCH": "1",
        }
        p = subprocess.run(
            ["git", "-c", "core.hooksPath=/dev/null", *args],
            cwd=self.repo, env=env, check=True, capture_output=True, text=True,
            timeout=30,
        )
        return p.stdout.strip()

    def write(self, path, content):
        target = self.repo / path
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(content, encoding="utf-8")

    def commit(self, message):
        self.git("add", "-A")
        self.git("commit", "-qm", message)
        return self.git("rev-parse", "HEAD")

    def test_safe_append_reports_counts_without_publishing(self):
        self.write("docs/changelog.txt", "new public note\n")
        head = self.commit("safe update")
        result = inventory(self.repo, self.before, head)
        self.assertEqual(result["outgoing_commits"], 1)
        self.assertEqual(result["changed_file_versions"], 1)
        self.assertGreaterEqual(result["historical_blob_count"], 1)
        self.assertGreater(result["historical_blob_bytes"], 0)
        self.assertTrue(result["path_preflight_passed"])
        self.assertTrue(result["full_history_blob_inventory_passed"])
        for flag in ("content_scanned", "source_independently_verified",
                     "publisher_authorized", "remote_write"):
            self.assertIs(result[flag], False)

    def test_temporary_sensitive_file_blocks_even_after_deletion(self):
        self.write(".env", "synthetic=not_a_credential\n")
        self.commit("introduced restricted path")
        (self.repo / ".env").unlink()
        head = self.commit("remove from final tip")
        with self.assertRaisesRegex(HistoryGateBlocked, "PreflightBlocked"):
            inventory(self.repo, self.before, head)
        blobs = materialize_history_blobs.enumerate_blobs(
            self.repo, self.before, head
        )
        self.assertGreaterEqual(len(blobs), 1)


    def test_preexisting_sensitive_path_deletion_blocks_inventory(self):
        self.write(".env", "synthetic=not_a_credential\\n")
        self.before = self.commit("sensitive file already in fork history")
        (self.repo / ".env").unlink()
        self.write("docs/note.md", "otherwise safe outgoing note\\n")
        head = self.commit("delete restricted baseline path")
        with self.assertRaisesRegex(HistoryGateBlocked, "PreflightBlocked"):
            inventory(self.repo, self.before, head)

    def test_non_ancestor_fork_tip_is_rejected(self):
        self.git("checkout", "-qb", "side", self.before)
        self.write("side.txt", "side branch\n")
        side = self.commit("other history")
        self.git("checkout", "main")
        self.write("docs/next.md", "public fixture\n")
        head = self.commit("main history")
        with self.assertRaises(HistoryGateBlocked):
            inventory(self.repo, side, head)

    def test_wrong_checked_out_head_is_rejected(self):
        self.write("docs/next.md", "public fixture\n")
        head = self.commit("new upstream")
        with self.assertRaises(HistoryGateBlocked):
            inventory(self.repo, head, self.before)

    def test_missing_source_ref_is_rejected(self):
        self.write("docs/next.md", "public fixture\n")
        head = self.commit("new upstream")
        with self.assertRaises(HistoryGateBlocked):
            inventory(self.repo, None, head)

    def test_missing_source_directory_is_rejected(self):
        with self.assertRaisesRegex(HistoryGateBlocked, "Missing local"):
            inventory(None, self.before, self.before)

    def test_oversized_historical_blob_blocks_without_publish(self):
        self.write("docs/next.md", "public fixture larger than limit\n")
        head = self.commit("new upstream")
        with mock.patch.object(materialize_history_blobs, "MAX_BLOB", 8):
            with self.assertRaisesRegex(HistoryGateBlocked, "ValueError"):
                inventory(self.repo, self.before, head)

    def test_unexpected_symlink_blocks(self):
        (self.repo / "shortcut").symlink_to("README.md")
        head = self.commit("introduce symlink")
        with self.assertRaisesRegex(HistoryGateBlocked, "PreflightBlocked"):
            inventory(self.repo, self.before, head)


if __name__ == "__main__":
    unittest.main()
