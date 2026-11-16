"""Regression coverage for attribute-independent, deleted-blob history scans."""
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
from materialize_history_blobs import enumerate_blobs, export


def git(repo, *args):
    env = {k: v for k, v in os.environ.items() if not k.startswith("GIT_")}
    return subprocess.run(["git", *args], cwd=repo, env=env, check=True,
                          capture_output=True, text=True, timeout=30).stdout.strip()


def initialize(repo):
    git(repo, "init", "-b", "main")
    git(repo, "config", "user.name", "Synthetic Scanner Regression")
    git(repo, "config", "user.email", "synthetic@example.invalid")
    (repo / "base.txt").write_text("base\n", encoding="utf-8")
    git(repo, "add", ".")
    git(repo, "commit", "-m", "public baseline")
    return git(repo, "rev-parse", "HEAD")


class HistoryBlobExportTests(unittest.TestCase):
    def test_deleted_diff_suppressed_blob_is_exported(self):
        with tempfile.TemporaryDirectory() as tmp:
            repo = Path(tmp) / "repo"
            repo.mkdir()
            base = initialize(repo)
            (repo / ".gitattributes").write_text("*.env -diff\n", encoding="utf-8")
            (repo / "hidden.env").write_text("SYNTHETIC_HISTORY_MARKER=only-test\n",
                                              encoding="utf-8")
            git(repo, "add", ".")
            git(repo, "commit", "-m", "historical hidden marker")
            blob = git(repo, "rev-parse", "HEAD:hidden.env")
            git(repo, "rm", "hidden.env")
            git(repo, "commit", "-m", "delete hidden marker")
            head = git(repo, "rev-parse", "HEAD")
            self.assertNotIn("SYNTHETIC_HISTORY_MARKER", git(
                repo, "log", "-p", base + "..HEAD"))
            destination = Path(tmp) / "blobs"
            export(repo, base, head, destination, Path(tmp) / "inventory.json")
            self.assertTrue((destination / (blob + ".txt")).read_text(
                encoding="utf-8").startswith("SYNTHETIC_HISTORY_MARKER=only-test\n"))
            manifest = json.loads((Path(tmp) / "inventory.json").read_text(encoding="utf-8"))
            self.assertIn(blob, [item["oid"] for item in manifest["blobs"]])

    def test_merge_resolution_blob_deleted_from_tip_is_exported(self):
        with tempfile.TemporaryDirectory() as tmp:
            repo = Path(tmp) / "repo"
            repo.mkdir()
            base = initialize(repo)
            git(repo, "branch", "upstream")
            (repo / "fork.txt").write_text("fork\n", encoding="utf-8")
            git(repo, "add", ".")
            git(repo, "commit", "-m", "fork")
            git(repo, "checkout", "upstream")
            (repo / "upstream.txt").write_text("upstream\n", encoding="utf-8")
            git(repo, "add", ".")
            git(repo, "commit", "-m", "upstream")
            git(repo, "checkout", "main")
            git(repo, "merge", "--no-commit", "--no-ff", "upstream")
            (repo / "merge.env").write_text("SYNTHETIC_MERGE_MARKER=only-test\n",
                                             encoding="utf-8")
            git(repo, "add", ".")
            git(repo, "commit", "-m", "add only during merge")
            blob = git(repo, "rev-parse", "HEAD:merge.env")
            git(repo, "rm", "merge.env")
            git(repo, "commit", "-m", "delete from final tip")
            head = git(repo, "rev-parse", "HEAD")
            self.assertIn((blob, len("SYNTHETIC_MERGE_MARKER=only-test\n")),
                          enumerate_blobs(repo, base, head))
            export(repo, base, head, Path(tmp) / "blobs", Path(tmp) / "inventory.json")
            self.assertTrue((Path(tmp) / "blobs" / (blob + ".txt")).is_file())

    def test_mismatched_head_or_preexisting_export_directory_blocks(self):
        with tempfile.TemporaryDirectory() as tmp:
            repo = Path(tmp) / "repo"
            repo.mkdir()
            base = initialize(repo)
            (repo / "new.txt").write_text("new\n", encoding="utf-8")
            git(repo, "add", ".")
            git(repo, "commit", "-m", "change")
            head = git(repo, "rev-parse", "HEAD")
            with self.assertRaises(ValueError):
                enumerate_blobs(repo, base, base)
            destination = Path(tmp) / "blobs"
            destination.mkdir()
            with self.assertRaises(ValueError):
                export(repo, base, head, destination, Path(tmp) / "inventory.json")

    def test_rename_only_history_has_valid_empty_blob_inventory(self):
        with tempfile.TemporaryDirectory() as tmp:
            repo = Path(tmp) / "repo"
            repo.mkdir()
            base = initialize(repo)
            git(repo, "mv", "base.txt", "renamed.txt")
            git(repo, "commit", "-m", "rename existing blob")
            head = git(repo, "rev-parse", "HEAD")
            self.assertEqual(enumerate_blobs(repo, base, head), [])
            export(repo, base, head, Path(tmp) / "blobs", Path(tmp) / "inventory.json")
            manifest = json.loads((Path(tmp) / "inventory.json").read_text(encoding="utf-8"))
            self.assertEqual(manifest["blobs"], [])

    def test_caller_git_environment_cannot_redirect_export(self):
        with tempfile.TemporaryDirectory() as tmp:
            repo = Path(tmp) / "repo"
            repo.mkdir()
            base = initialize(repo)
            (repo / "new.txt").write_text("new\n", encoding="utf-8")
            git(repo, "add", ".")
            git(repo, "commit", "-m", "change")
            head = git(repo, "rev-parse", "HEAD")
            with patch.dict(os.environ, {"GIT_DIR": "/definitely/not/this/repo",
                                        "GIT_INDEX_FILE": "/missing/index"}):
                self.assertTrue(enumerate_blobs(repo, base, head))


if __name__ == "__main__":
    unittest.main()
