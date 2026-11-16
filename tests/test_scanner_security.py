"""Read-only staging-scanner policy and merge-history regression tests."""
import os
from pathlib import Path
import subprocess
import tempfile
import tomllib
import unittest

ROOT = Path(__file__).resolve().parents[1]
WORKFLOW = ROOT / ".github/workflows/merge-v2-policy.yml"
TRUSTED = ROOT / "ci/gitleaks-trusted.toml"


def safe_git(repo, *args):
    unsafe = (
        "GIT_DIR", "GIT_WORK_TREE", "GIT_INDEX_FILE", "GIT_COMMON_DIR",
        "GIT_OBJECT_DIRECTORY", "GIT_ALTERNATE_OBJECT_DIRECTORIES",
        "GIT_NAMESPACE", "GIT_CEILING_DIRECTORIES",
    )
    env = {k: v for k, v in os.environ.items() if k not in unsafe}
    return subprocess.run(
        ["git", *args], cwd=repo, env=env, capture_output=True,
        text=True, timeout=30, check=True,
    ).stdout.strip()


class ScannerPolicyTests(unittest.TestCase):
    def test_trusted_policy_inherits_pinned_binary_defaults_without_allowlists(self):
        policy = tomllib.loads(TRUSTED.read_text(encoding="utf-8"))
        self.assertEqual(policy["extend"], {"useDefault": True})
        self.assertNotIn("rules", policy)
        self.assertNotIn("allowlist", policy)
        self.assertNotIn("allowlists", policy)

    def test_all_scanners_ignore_source_allow_comments_and_use_trusted_config(self):
        flow = WORKFLOW.read_text(encoding="utf-8")
        self.assertEqual(flow.count("--ignore-gitleaks-allow"), 6)
        self.assertEqual(flow.count("--config /trusted/config.toml"), 6)
        self.assertEqual(flow.count("--gitleaks-ignore-path /trusted"), 6)
        self.assertEqual(flow.count('romarr-v2-scanner-trusted:/trusted:ro'), 6)
        self.assertIn("candidate contains a Gitleaks ignore file", flow)
        self.assertIn("find \"$SOURCE\" -name '.gitleaksignore'", flow)

    def test_history_scanner_covers_raw_blobs_and_not_diff_output(self):
        flow = WORKFLOW.read_text(encoding="utf-8")
        start = flow.index("      - name: Scan all newly reachable historical Git blobs")
        end = flow.index("      - name: Run candidate Python tests", start)
        history = flow[start:end]
        self.assertIn("scripts/materialize_history_blobs.py", history)
        self.assertIn('--base "$BASE_SHA" --head "$CANDIDATE_SHA"', history)
        self.assertIn('-v "$BLOBS:/source:ro"', history)
        self.assertIn("dir --redact --config /trusted/config.toml", history)
        self.assertIn("trap 'rm -rf --", history)
        self.assertNotIn("--diff-merges", history)
        self.assertNotIn("git --redact", history)

    def test_canary_requires_real_pinned_scanner_detection(self):
        flow = WORKFLOW.read_text(encoding="utf-8")
        self.assertIn("Prove pinned trusted scanner catches a deleted", flow)
        self.assertIn("materialize_history_blobs.py", flow)
        self.assertIn("item.get('RuleID') == 'github-pat'", flow)
        self.assertIn('SCAN_EXIT="$?"', flow)
        self.assertIn("PDF_VERIFY_EXIT", flow)
        self.assertIn("opaque historical blob failed to trigger", flow)
        self.assertIn("scripts/verify_history_scan.py", flow)
        self.assertIn("hashicorp-tf-password", flow)
        self.assertIn("materialize_history_paths.py", flow)
        self.assertIn("TF_VERIFY_EXIT", flow)
        self.assertIn('-v "$PATH_BLOBS:/source:ro"', flow)

    def test_synthetic_merge_created_marker_not_hidden_by_default_git_log(self):
        with tempfile.TemporaryDirectory() as tmp:
            repo = Path(tmp)
            safe_git(repo, "init", "-b", "main")
            safe_git(repo, "config", "user.name", "Synthetic CI Test")
            safe_git(repo, "config", "user.email", "synthetic@example.invalid")
            (repo / "base.txt").write_text("base\n", encoding="utf-8")
            safe_git(repo, "add", ".")
            safe_git(repo, "commit", "-m", "base")
            base = safe_git(repo, "rev-parse", "HEAD")
            safe_git(repo, "branch", "upstream")
            (repo / "fork.txt").write_text("fork\n", encoding="utf-8")
            safe_git(repo, "add", ".")
            safe_git(repo, "commit", "-m", "fork")
            safe_git(repo, "checkout", "upstream")
            (repo / "upstream.txt").write_text("upstream\n", encoding="utf-8")
            safe_git(repo, "add", ".")
            safe_git(repo, "commit", "-m", "upstream")
            safe_git(repo, "checkout", "main")
            safe_git(repo, "merge", "--no-commit", "--no-ff", "upstream")
            (repo / "synthetic.env").write_text(
                "SYNTHETIC_MARKER=not-a-real-secret\n", encoding="utf-8"
            )
            safe_git(repo, "add", ".")
            safe_git(repo, "commit", "-m", "synthetic merge-resolution marker")
            safe_git(repo, "rm", "synthetic.env")
            safe_git(repo, "commit", "-m", "delete marker after merge")
            without = safe_git(repo, "log", "-p", "-U0", "--all", base + "..HEAD")
            with_merges = safe_git(
                repo, "log", "-p", "-U0", "--all", "--diff-merges=separate",
                base + "..HEAD",
            )
            self.assertNotIn("+SYNTHETIC_MARKER=", without)
            self.assertIn("+SYNTHETIC_MARKER=", with_merges)


if __name__ == "__main__":
    unittest.main()
