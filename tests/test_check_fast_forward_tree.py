"""Actual temporary Git-history tests for the read-only FF path preflight."""
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
from check_fast_forward_tree import PreflightBlocked, inspect


class FastForwardPathTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.repo = Path(self.tmp.name) / "source"
        self.repo.mkdir()
        self.git("init", "-q", "-b", "main")
        self.git("config", "user.name", "Synthetic Test")
        self.git("config", "user.email", "test@example.invalid")
        self.write("README.md", "public fixture\n")
        self.commit("baseline")
        self.base = self.git("rev-parse", "HEAD")

    def git(self, *args):
        result = subprocess.run(
            ["git", "-c", "core.hooksPath=/dev/null", *args],
            cwd=self.repo, check=True, capture_output=True, text=True,
        )
        return result.stdout.strip()

    def write(self, path, content):
        target = self.repo / path
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(content, encoding="utf-8")

    def commit(self, message):
        self.git("add", "-A")
        self.git("commit", "-qm", message)
        return self.git("rev-parse", "HEAD")

    def test_safe_append(self):
        self.write("docs/readme.md", "public release note\n")
        head = self.commit("safe append")
        self.assertEqual(inspect(self.repo, self.base, head),
                         {"commits": 1, "changed_file_versions": 1})

    def test_hidden_sensitive_path_added_then_deleted(self):
        self.write(".env", "synthetic=not-a-secret\n")
        self.commit("unsafe file")
        (self.repo / ".env").unlink()
        head = self.commit("delete suspicious path before tip")
        with self.assertRaisesRegex(PreflightBlocked, "Sensitive"):
            inspect(self.repo, self.base, head)

    def test_changed_workflow_needs_review(self):
        self.write(".github/workflows/publish.yml", "name: restricted\n")
        head = self.commit("introduce workflow")
        with self.assertRaisesRegex(PreflightBlocked, "Sensitive"):
            inspect(self.repo, self.base, head)

    def test_symlink_rejected(self):
        (self.repo / "shortlink").symlink_to("README.md")
        head = self.commit("add symlink")
        with self.assertRaisesRegex(PreflightBlocked, "symlink"):
            inspect(self.repo, self.base, head)

    def test_new_executable_rejected(self):
        self.write("scripts/deploy.sh", "echo example\n")
        head = self.commit("new executable script")
        with self.assertRaisesRegex(PreflightBlocked, "executable"):
            inspect(self.repo, self.base, head)

    def test_wrong_tip_rejected(self):
        self.write("docs/test.md", "a\n")
        head = self.commit("ahead")
        with self.assertRaisesRegex(PreflightBlocked, "differs"):
            inspect(self.repo, head, self.base)

    def test_nonancestor_rejected(self):
        self.git("checkout", "-qb", "other", self.base)
        self.write("other.txt", "other\n")
        other = self.commit("other branch")
        self.git("checkout", "main")
        self.write("safe.txt", "new\n")
        head = self.commit("separate branch")
        with self.assertRaisesRegex(PreflightBlocked, "ancestry"):
            inspect(self.repo, other, head)

    def test_identical_rejected(self):
        with self.assertRaisesRegex(PreflightBlocked, "Invalid expected upstream"):
            inspect(self.repo, self.base, self.base)


if __name__ == "__main__":
    unittest.main()
