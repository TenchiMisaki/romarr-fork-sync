"""Actual temporary Git-history tests for the read-only FF path preflight."""
import os
from unittest import mock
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
        env = {
            "PATH": os.environ.get("PATH", ""),
            "HOME": "/nonexistent",
            "GIT_CONFIG_NOSYSTEM": "1",
            "GIT_CONFIG_GLOBAL": "/dev/null",
            "GIT_TERMINAL_PROMPT": "0",
            "GIT_NO_LAZY_FETCH": "1",
        }
        result = subprocess.run(
            ["git", "-c", "core.hooksPath=/dev/null", *args],
            cwd=self.repo, env=env, check=True, capture_output=True, text=True,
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


    def test_deleted_sensitive_baseline_path_needs_review(self):
        self.write(".env", "synthetic=not-a-secret\\n")
        self.base = self.commit("restricted path already in fork baseline")
        (self.repo / ".env").unlink()
        self.write("docs/note.md", "ordinary outgoing file\\n")
        head = self.commit("delete preexisting sensitive path")
        with self.assertRaisesRegex(PreflightBlocked, "Sensitive"):
            inspect(self.repo, self.base, head)

    def test_temporarily_deleted_baseline_path_needs_review(self):
        self.write(".env", "synthetic=not-a-secret\\n")
        self.base = self.commit("restricted baseline")
        (self.repo / ".env").unlink()
        self.commit("temporarily delete restricted baseline")
        self.write(".env", "synthetic=not-a-secret\\n")
        head = self.commit("restore restricted path before tip")
        with self.assertRaisesRegex(PreflightBlocked, "Sensitive"):
            inspect(self.repo, self.base, head)

    def test_deletion_of_ordinary_baseline_file_is_allowed(self):
        (self.repo / "README.md").unlink()
        self.write("docs/note.md", "ordinary outgoing file\\n")
        head = self.commit("normal removal and note addition")
        self.assertEqual(inspect(self.repo, self.base, head),
                         {"commits": 1, "changed_file_versions": 1})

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

    def test_shallow_repository_rejected(self):
        self.write("docs/next.md", "safe\n")
        head = self.commit("new commit")
        (self.repo / ".git" / "shallow").write_text(head + "\n", encoding="ascii")
        with self.assertRaisesRegex(PreflightBlocked, "Shallow"):
            inspect(self.repo, self.base, head)

    def test_deleted_existing_workflow_rejected_even_if_restored(self):
        self.write(".github/workflows/original.yml", "name: baseline\n")
        self.base = self.commit("existing workflow")
        (self.repo / ".github/workflows/original.yml").unlink()
        self.commit("delete workflow")
        self.write(".github/workflows/original.yml", "name: baseline\n")
        head = self.commit("restore workflow")
        with self.assertRaisesRegex(PreflightBlocked, "workflow deletion"):
            inspect(self.repo, self.base, head)

    def test_fixture_git_ignores_inherited_repository_override(self):
        with mock.patch.dict(os.environ, {
            "GIT_DIR": "/definitely/not/this/repository",
            "GIT_WORK_TREE": "/definitely/not/this/repository",
        }):
            self.assertEqual(self.git("rev-parse", "HEAD"), self.base)


if __name__ == "__main__":
    unittest.main()
