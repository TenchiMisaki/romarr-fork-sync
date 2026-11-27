"""Fail-closed publication scope for exact validated upstream merges."""
import subprocess
import tempfile
import unittest
from pathlib import Path

from scripts.run_vm_sync_preflight import source_scope


class SourceScopeTests(unittest.TestCase):
    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory()
        self.repo = Path(self.temporary.name) / "repo"
        self.repo.mkdir()
        self.git("init", "-q", "-b", "main")
        self.git("config", "user.name", "Scope Test")
        self.git("config", "user.email", "scope-test@example.invalid")
        (self.repo / "README.md").write_text("base\\n")
        self.git("add", "README.md")
        self.git("commit", "-q", "-m", "base")
        self.base = self.git("rev-parse", "HEAD")

        self.git("checkout", "-q", "-b", "fork")
        (self.repo / "fork-only.txt").write_text("retained fork content\\n")
        self.git("add", "fork-only.txt")
        self.git("commit", "-q", "-m", "fork-only")
        self.fork = self.git("rev-parse", "HEAD")

        self.git("checkout", "-q", "-b", "upstream", self.base)
        (self.repo / "romarr").mkdir()
        (self.repo / "romarr/app.py").write_text("app change\\n")
        (self.repo / ".github").mkdir()
        (self.repo / ".github/workflows").mkdir()
        (self.repo / ".github/workflows/check.yml").write_text("name: upstream workflow\\n")
        (self.repo / "tests").mkdir()
        (self.repo / "tests/test_app.py").write_text("upstream test\\n")
        self.git("add", "romarr/app.py", ".github/workflows/check.yml", "tests/test_app.py")
        self.git("commit", "-q", "-m", "upstream application and workflow changes")
        self.upstream = self.git("rev-parse", "HEAD")

        self.git("checkout", "-q", "fork")
        self.git("merge", "-q", "--no-ff", "--no-edit", "upstream")
        self.candidate = self.git("rev-parse", "HEAD")
        self.receipt = {
            "fork_sha": self.fork,
            "upstream_sha": self.upstream,
            "candidate_sha": self.candidate,
        }

    def tearDown(self):
        self.temporary.cleanup()

    def git(self, *args, binary=False):
        result = subprocess.run(
            ["git", *args],
            cwd=self.repo,
            capture_output=True,
            check=True,
        )
        return result.stdout if binary else result.stdout.decode().strip()

    def test_exact_merge_accepts_validated_upstream_app_test_and_workflow_changes(self):
        self.assertTrue(source_scope(self.git, self.receipt))

    def test_candidate_with_extra_unreviewed_commit_is_rejected(self):
        (self.repo / "local-only.txt").write_text("must not publish\\n")
        self.git("add", "local-only.txt")
        self.git("commit", "-q", "-m", "extra local commit")
        self.receipt["candidate_sha"] = self.git("rev-parse", "HEAD")
        self.assertFalse(source_scope(self.git, self.receipt))

    def test_candidate_with_non_merge_tree_is_rejected(self):
        (self.repo / "unexpected.txt").write_text("not in source pair\\n")
        self.git("add", "unexpected.txt")
        tree = self.git("write-tree")
        candidate = self.git(
            "-c", "user.name=Scope Test",
            "-c", "user.email=scope-test@example.invalid",
            "commit-tree", tree, "-p", self.fork, "-p", self.upstream,
            "-m", "merge with extra content",
        )
        self.receipt["candidate_sha"] = candidate
        self.assertFalse(source_scope(self.git, self.receipt))


if __name__ == "__main__":
    unittest.main()
