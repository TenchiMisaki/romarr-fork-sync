"""Regression tests for historical filename and per-blob raw scan coexistence."""
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
from materialize_history_blobs import export
from materialize_history_paths import checked_path, export_paths, has_path_restricted_rule, PATH_RESTRICTED_RULES
from verify_history_scan import verify


def git(repo, *args):
    env = {k: v for k, v in os.environ.items() if not k.startswith("GIT_")}
    return subprocess.run(["git", *args], cwd=repo, env=env, text=True,
                          capture_output=True, check=True, timeout=30).stdout.strip()


def setup(repo):
    git(repo, "init", "-b", "main")
    git(repo, "config", "user.name", "Synthetic Private CI")
    git(repo, "config", "user.email", "synthetic@example.invalid")
    (repo / "base.txt").write_text("base\n", encoding="utf-8")
    git(repo, "add", ".")
    git(repo, "commit", "-m", "base")
    return git(repo, "rev-parse", "HEAD")


class HistoricalPathScanTests(unittest.TestCase):
    def test_deleted_terraform_password_retains_original_extension(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            repo = root / "repo"
            repo.mkdir()
            base = setup(repo)
            (repo / ".gitattributes").write_text("*.tf -diff\n", encoding="utf-8")
            (repo / "main.tf").write_text('password = "n7q2v9x4"\n', encoding="utf-8")
            git(repo, "add", ".")
            git(repo, "commit", "-m", "synthetic path-aware example")
            oid = git(repo, "rev-parse", "HEAD:main.tf")
            git(repo, "rm", "main.tf")
            git(repo, "commit", "-m", "delete terraform before tip")
            head = git(repo, "rev-parse", "HEAD")
            export(repo, base, head, root / "raw", root / "raw.json")
            export_paths(repo, base, head, root / "raw", root / "raw.json",
                         root / "paths", root / "paths.json")
            raw_manifest = json.loads((root / "raw.json").read_text(encoding="utf-8"))
            path_manifest = json.loads((root / "paths.json").read_text(encoding="utf-8"))
            self.assertIn(oid, [entry["oid"] for entry in raw_manifest["blobs"]])
            self.assertIn({"oid": oid, "file": oid + "/main.tf",
                           "line": next(x["line"] for x in raw_manifest["blobs"] if x["oid"] == oid)},
                          path_manifest["blobs"])
            self.assertTrue((root / "paths" / oid / "main.tf").read_bytes().startswith(
                b'password = "n7q2v9x4"\n'))
            self.assertTrue((root / "raw" / (oid + ".txt")).is_file())

    def test_same_blob_used_under_multiple_historical_paths_is_scanned_twice(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            repo = root / "repo"
            repo.mkdir()
            base = setup(repo)
            (repo / "foo.tf").write_text('password = "n7q2v9x4"\n', encoding="utf-8")
            git(repo, "add", ".")
            git(repo, "commit", "-m", "first path")
            oid = git(repo, "rev-parse", "HEAD:foo.tf")
            git(repo, "mv", "foo.tf", "bar.hcl")
            git(repo, "commit", "-m", "second path same object")
            head = git(repo, "rev-parse", "HEAD")
            export(repo, base, head, root / "raw", root / "raw.json")
            export_paths(repo, base, head, root / "raw", root / "raw.json",
                         root / "paths", root / "paths.json")
            aliases = [entry["file"] for entry in json.loads(
                (root / "paths.json").read_text(encoding="utf-8"))["blobs"] if entry["oid"] == oid]
            self.assertEqual(aliases, [oid + "/bar.hcl", oid + "/foo.tf"])
            self.assertTrue(all((root / "paths" / name).is_file() for name in aliases))

    def test_pinned_five_path_rules_match_only_relevant_filenames(self):
        self.assertEqual(set(PATH_RESTRICTED_RULES), {
            "freemius-secret-key", "hashicorp-tf-password",
            "kubernetes-secret-yaml", "nuget-config-password", "pkcs12-file"
        })
        for name in ("component.PHP", "main.tf", "subdir/main.hcl",
                     "k8s/secret.yaml", "k8s/secret.yml",
                     "configs/NuGet.Config", "certificate.p12", "secret.pfx"):
            with self.subTest(eligible=name):
                self.assertTrue(has_path_restricted_rule(name))
        for name in ("image.png", "icon.svg", "photo.jpg", "Dockerfile.browser",
                     "application.py", "hidden.env", "ordinary.txt"):
            with self.subTest(excluded=name):
                self.assertFalse(has_path_restricted_rule(name))

    def test_all_raw_blobs_still_present_when_path_aliases_empty(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            repo = root / "repo"
            repo.mkdir()
            base = setup(repo)
            (repo / "image.png").write_bytes(b"SYNTHETIC_NOT_A_REAL_IMAGE\n")
            git(repo, "add", ".")
            git(repo, "commit", "-m", "image-only content")
            head = git(repo, "rev-parse", "HEAD")
            export(repo, base, head, root / "raw", root / "raw.json")
            export_paths(repo, base, head, root / "raw", root / "raw.json",
                         root / "paths", root / "paths.json")
            self.assertGreater(len(json.loads(
                (root / "raw.json").read_text(encoding="utf-8"))["blobs"]), 0)
            self.assertEqual(json.loads(
                (root / "paths.json").read_text(encoding="utf-8"))["blobs"], [])

    def test_unsafe_git_paths_fail_closed(self):
        for path in (b"../escape.tf", b"/absolute.tf", b"dot/./file.tf",
                     b"x/.git/config", b"back\\slash.tf", b"bad\nname.tf",
                     b"invalid\xff.tf"):
            with self.subTest(path=path), self.assertRaises(ValueError):
                checked_path(path)

    def test_path_aware_findings_are_bound_and_real_secret_blocks(self):
        oid = "a" * 40
        entry = {"oid": oid, "file": oid + "/main.tf", "line": 5}
        canary = {"File": "/source/" + oid + "/main.tf",
                  "RuleID": "github-pat", "StartLine": 5}
        self.assertEqual(verify({"blobs": [entry]}, [canary], 1), 1)
        with self.assertRaises(ValueError):
            verify({"blobs": [entry]}, [canary, {
                "File": canary["File"], "RuleID": "hashicorp-tf-password", "StartLine": 1
            }], 1)
        with self.assertRaises(ValueError):
            verify({"blobs": [{"oid": oid, "file": "../outside", "line": 5}]},
                   [canary], 1)


if __name__ == "__main__":
    unittest.main()
