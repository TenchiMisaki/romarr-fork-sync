"""Fail-closed archive export-attribute tests using synthetic local Git objects."""
import subprocess
import tempfile
import unittest
from pathlib import Path

from scripts.package_candidate import reject_archive_transformations


def git(repo, *args):
    return subprocess.run(
        ["git", *args], cwd=repo, capture_output=True, text=True,
        check=True, timeout=30,
    ).stdout.strip()


class ExportAttributesTests(unittest.TestCase):
    def build(self, root, attributes=None):
        repo = root / "source"
        repo.mkdir()
        git(repo, "init", "-b", "main")
        git(repo, "config", "user.name", "Synthetic Test")
        git(repo, "config", "user.email", "synthetic@example.invalid")
        (repo / "ordinary.txt").write_text("$Format:%H$\n", encoding="utf-8")
        if attributes is not None:
            (repo / ".gitattributes").write_text(attributes, encoding="utf-8")
        git(repo, "add", ".")
        git(repo, "commit", "-m", "synthetic tree")
        return repo, git(repo, "rev-parse", "HEAD")

    def test_no_export_attributes_passes(self):
        with tempfile.TemporaryDirectory() as tmp:
            repo, sha = self.build(Path(tmp))
            reject_archive_transformations(repo, sha)

    def test_export_ignore_rejected(self):
        with tempfile.TemporaryDirectory() as tmp:
            repo, sha = self.build(Path(tmp), "ordinary.txt export-ignore\n")
            with self.assertRaisesRegex(ValueError, "transform"):
                reject_archive_transformations(repo, sha)

    def test_export_subst_rejected(self):
        with tempfile.TemporaryDirectory() as tmp:
            repo, sha = self.build(Path(tmp), "ordinary.txt export-subst\n")
            with self.assertRaisesRegex(ValueError, "transform"):
                reject_archive_transformations(repo, sha)

    def test_unset_attribute_is_allowed(self):
        with tempfile.TemporaryDirectory() as tmp:
            repo, sha = self.build(
                Path(tmp), "ordinary.txt -export-ignore -export-subst\n"
            )
            reject_archive_transformations(repo, sha)

    def test_directory_trailing_slash_export_ignore_rejected(self):
        with tempfile.TemporaryDirectory() as tmp:
            repo, _ = self.build(Path(tmp), "subdir/ export-ignore\n")
            folder = repo / "subdir"
            folder.mkdir()
            (folder / "file.txt").write_text("hello", encoding="utf-8")
            git(repo, "add", ".")
            git(repo, "commit", "-m", "tracked directory with trailing-slash rule")
            sha = git(repo, "rev-parse", "HEAD")
            with self.assertRaisesRegex(ValueError, "transform"):
                reject_archive_transformations(repo, sha)

    def test_directory_trailing_slash_export_subst_rejected(self):
        with tempfile.TemporaryDirectory() as tmp:
            repo, _ = self.build(Path(tmp), "subdir/ export-subst\n")
            folder = repo / "subdir"
            folder.mkdir()
            (folder / "file.txt").write_text("$Format:%H$\n", encoding="utf-8")
            git(repo, "add", ".")
            git(repo, "commit", "-m", "tracked directory with export-subst rule")
            sha = git(repo, "rev-parse", "HEAD")
            with self.assertRaisesRegex(ValueError, "transform"):
                reject_archive_transformations(repo, sha)

    def test_directory_export_ignore_rejected(self):
        with tempfile.TemporaryDirectory() as tmp:
            repo, sha = self.build(Path(tmp), "subdir export-ignore\n")
            folder = repo / "subdir"
            folder.mkdir()
            (folder / "file.txt").write_text("hello", encoding="utf-8")
            git(repo, "add", ".")
            git(repo, "commit", "-m", "add tracked directory")
            sha = git(repo, "rev-parse", "HEAD")
            with self.assertRaisesRegex(ValueError, "transform"):
                reject_archive_transformations(repo, sha)


if __name__ == "__main__":
    unittest.main()
