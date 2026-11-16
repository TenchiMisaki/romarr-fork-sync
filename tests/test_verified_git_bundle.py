"""Synthetic offline Git-object evidence tests: no GitHub token or remote push."""
import json
import subprocess
import os
from unittest import mock
import tempfile
from pathlib import Path
import unittest

from scripts.verified_git_bundle import BundleBlocked, create_bundle, inspect_bundle


GIT_OVERRIDE_VARS = frozenset((
    "GIT_DIR", "GIT_WORK_TREE", "GIT_INDEX_FILE", "GIT_COMMON_DIR",
    "GIT_OBJECT_DIRECTORY", "GIT_ALTERNATE_OBJECT_DIRECTORIES",
    "GIT_NAMESPACE", "GIT_CEILING_DIRECTORIES",
    "GIT_GRAFT_FILE", "GIT_SHALLOW_FILE",
))


def clean_git_env():
    return {k: v for k, v in os.environ.items() if k not in GIT_OVERRIDE_VARS}


def run(root, *args):
    result = subprocess.run(["git", *args], cwd=root, capture_output=True,
                            text=True, env=clean_git_env(), timeout=30, check=True)
    return result.stdout.strip()


def build_case(root):
    repo = root / "source"
    repo.mkdir()
    run(repo, "init", "-b", "main")
    run(repo, "config", "user.email", "synthetic@example.invalid")
    run(repo, "config", "user.name", "Synthetic test")
    (repo / "base.txt").write_text("base", encoding="utf-8")
    run(repo, "add", "base.txt")
    run(repo, "commit", "-m", "base")
    run(repo, "branch", "upstream")
    (repo / "fork.txt").write_text("fork", encoding="utf-8")
    run(repo, "add", "fork.txt")
    run(repo, "commit", "-m", "fork")
    fork = run(repo, "rev-parse", "HEAD")
    run(repo, "checkout", "upstream")
    (repo / "upstream.txt").write_text("upstream", encoding="utf-8")
    run(repo, "add", "upstream.txt")
    run(repo, "commit", "-m", "upstream")
    upstream = run(repo, "rev-parse", "HEAD")
    run(repo, "checkout", "main")
    run(repo, "merge", "--no-ff", "--no-edit", upstream)
    sha = run(repo, "rev-parse", "HEAD")
    tree = run(repo, "rev-parse", "HEAD^{tree}")
    receipt = root / "receipt.json"
    receipt.write_text(json.dumps({
        "fork_sha": fork, "upstream_sha": upstream,
        "candidate_sha": sha, "candidate_tree_sha": tree,
        "disposition": "merge-candidate",
        "promotion_authorized": False, "remote_write": False,
    }), encoding="utf-8")
    return repo, receipt, root / "candidate.bundle"


class BundleTransportTests(unittest.TestCase):
    def setUp(self):
        # Preserve the caller's environment; imported Git functions run inside this scope.
        patcher = mock.patch.dict(os.environ, clean_git_env(), clear=True)
        patcher.start()
        self.addCleanup(patcher.stop)


    def test_bundle_roundtrip_without_checkout(self):
        with tempfile.TemporaryDirectory() as path:
            root = Path(path)
            repo, receipt, bundle = build_case(root)
            create_bundle(repo, receipt, bundle)
            result = inspect_bundle(bundle, receipt)
            self.assertEqual(result["candidate_sha"], run(repo, "rev-parse", "HEAD"))

    def test_independent_exact_identity_matches_verified_bundle(self):
        with tempfile.TemporaryDirectory() as path:
            root = Path(path)
            repo, receipt, bundle = build_case(root)
            saved = create_bundle(repo, receipt, bundle)
            expected = {key: saved[key] for key in
                        ("candidate_sha", "candidate_tree_sha", "fork_sha", "upstream_sha")}
            self.assertEqual(inspect_bundle(bundle, receipt, expected=expected)["candidate_sha"],
                             saved["candidate_sha"])

    def test_independent_identity_rejects_self_consistent_modified_receipt(self):
        with tempfile.TemporaryDirectory() as path:
            root = Path(path)
            repo, receipt, bundle = build_case(root)
            saved = create_bundle(repo, receipt, bundle)
            expected = {key: saved[key] for key in
                        ("candidate_sha", "candidate_tree_sha", "fork_sha", "upstream_sha")}
            expected["candidate_sha"] = "f" * 40
            with self.assertRaises(BundleBlocked):
                inspect_bundle(bundle, receipt, expected=expected)

    def test_changed_bytes_block(self):
        with tempfile.TemporaryDirectory() as path:
            root = Path(path)
            repo, receipt, bundle = build_case(root)
            create_bundle(repo, receipt, bundle)
            with bundle.open("ab") as writer:
                writer.write(b"corrupt")
            with self.assertRaises(BundleBlocked):
                inspect_bundle(bundle, receipt)

    def test_modified_parent_receipt_blocks(self):
        with tempfile.TemporaryDirectory() as path:
            root = Path(path)
            repo, receipt, bundle = build_case(root)
            create_bundle(repo, receipt, bundle)
            data = json.loads(receipt.read_text(encoding="utf-8"))
            data["upstream_sha"] = "0" * 40
            receipt.write_text(json.dumps(data), encoding="utf-8")
            with self.assertRaises(BundleBlocked):
                inspect_bundle(bundle, receipt)

    def test_modified_tree_receipt_blocks(self):
        with tempfile.TemporaryDirectory() as path:
            root = Path(path)
            repo, receipt, bundle = build_case(root)
            create_bundle(repo, receipt, bundle)
            data = json.loads(receipt.read_text(encoding="utf-8"))
            data["candidate_tree_sha"] = "1" * 40
            receipt.write_text(json.dumps(data), encoding="utf-8")
            with self.assertRaises(BundleBlocked):
                inspect_bundle(bundle, receipt)

    def test_missing_bundle_blocks(self):
        with tempfile.TemporaryDirectory() as path:
            root = Path(path)
            _, receipt, bundle = build_case(root)
            with self.assertRaises(BundleBlocked):
                inspect_bundle(bundle, receipt)

    def test_nonmerge_branch_blocks(self):
        with tempfile.TemporaryDirectory() as path:
            root = Path(path)
            repo, receipt, bundle = build_case(root)
            data = json.loads(receipt.read_text(encoding="utf-8"))
            data["disposition"] = "ahead-noop"
            receipt.write_text(json.dumps(data), encoding="utf-8")
            with self.assertRaises(BundleBlocked):
                create_bundle(repo, receipt, bundle)

    def test_relative_output_is_resolved_before_changing_git_cwd(self):
        with tempfile.TemporaryDirectory() as path:
            root = Path(path)
            repo, receipt, _ = build_case(root)
            import os
            from unittest.mock import patch
            with patch("os.getcwd", return_value=str(root)):
                # Path.resolve consults cwd; Git must target the original caller dir.
                result = create_bundle(repo, receipt, "relative.bundle")
            self.assertEqual(result["git_bundle_sha256"], __import__("hashlib").sha256((root / "relative.bundle").read_bytes()).hexdigest())
            self.assertTrue((root / "relative.bundle").is_file())
            self.assertFalse((repo / "relative.bundle").exists())

    def test_preexisting_bundle_is_not_overwritten(self):
        with tempfile.TemporaryDirectory() as path:
            root = Path(path)
            repo, receipt, bundle = build_case(root)
            bundle.write_text("protected", encoding="utf-8")
            with self.assertRaises(BundleBlocked):
                create_bundle(repo, receipt, bundle)
            self.assertEqual(bundle.read_text(), "protected")

    def test_changed_tracked_source_blocks(self):
        with tempfile.TemporaryDirectory() as path:
            root = Path(path)
            repo, receipt, bundle = build_case(root)
            (repo / "fork.txt").write_text("modified", encoding="utf-8")
            with self.assertRaises(BundleBlocked):
                create_bundle(repo, receipt, bundle)

    def test_no_remote_write_flag_allowed(self):
        with tempfile.TemporaryDirectory() as path:
            root = Path(path)
            repo, receipt, bundle = build_case(root)
            data = json.loads(receipt.read_text(encoding="utf-8"))
            data["promotion_authorized"] = True
            receipt.write_text(json.dumps(data), encoding="utf-8")
            with self.assertRaises(BundleBlocked):
                create_bundle(repo, receipt, bundle)


if __name__ == "__main__":
    unittest.main()
