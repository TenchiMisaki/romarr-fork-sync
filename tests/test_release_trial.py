"""Exercise the version-only gate with an actual two-parent Git bundle."""
import json
from pathlib import Path
import tempfile
import unittest

from scripts.release_trial import ANDROID, BUILD_SCRIPT, WINDOWS, ReleaseTrialBlocked
from scripts.verified_git_bundle import create_bundle, inspect_bundle, open_verified_bundle
from test_verified_git_bundle import run


def build_release_bundle(root, extra_edit=False):
    repo = root / "source"
    repo.mkdir()
    run(repo, "init", "-b", "main")
    run(repo, "config", "user.email", "synthetic@example.invalid")
    run(repo, "config", "user.name", "Synthetic test")
    files = {
        ANDROID: "  versionCode Integer.parseInt(System.getenv('ROMARR_ANDROID_VERSION_CODE') ?: '10')\n"
                 "  versionName (System.getenv('ROMARR_ANDROID_VERSION') ?: '1.13.2')\n",
        WINDOWS: "    <Version>1.13.2</Version><Product>ROMarr</Product><Company>MoveWeight</Company>\n",
        BUILD_SCRIPT: "    [string]$Version = '1.13.2',\n",
    }
    for path, content in files.items():
        target = repo / path
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(content, encoding="utf-8")
    run(repo, "add", ".")
    run(repo, "commit", "-m", "base")
    run(repo, "branch", "upstream")
    (repo / BUILD_SCRIPT).write_text(files[BUILD_SCRIPT] + "# fork build customization\n", encoding="utf-8")
    run(repo, "commit", "-am", "fork customization")
    fork = run(repo, "rev-parse", "HEAD")
    run(repo, "checkout", "upstream")
    for path, content in files.items():
        next_version = content.replace("1.13.2", "1.14.1").replace("'10'", "'11'")
        (repo / path).write_text(next_version, encoding="utf-8")
    run(repo, "commit", "-am", "official version bump")
    upstream = run(repo, "rev-parse", "HEAD")
    run(repo, "checkout", "main")
    run(repo, "merge", "--no-ff", "--no-commit", "-Xours", upstream)
    fork_build = files[BUILD_SCRIPT].replace("1.13.2", "1.14.1")
    if not extra_edit:
        fork_build += "# fork build customization\n"
    (repo / BUILD_SCRIPT).write_text(fork_build, encoding="utf-8")
    run(repo, "add", BUILD_SCRIPT)
    run(repo, "commit", "-m", "candidate")
    expected = {
        "fork_sha": fork,
        "upstream_sha": upstream,
        "candidate_sha": run(repo, "rev-parse", "HEAD"),
        "candidate_tree_sha": run(repo, "rev-parse", "HEAD^{tree}"),
    }
    receipt = root / "receipt.json"
    receipt.write_text(json.dumps({**expected, "disposition": "merge-candidate",
                                   "promotion_authorized": False, "remote_write": False}), encoding="utf-8")
    bundle = root / "candidate.bundle"
    create_bundle(repo, receipt, bundle)
    return bundle, receipt, expected


class ReleaseTrialTests(unittest.TestCase):
    def test_verified_publisher_repository_lives_only_inside_context(self):
        with tempfile.TemporaryDirectory() as directory:
            bundle, receipt, expected = build_release_bundle(Path(directory))
            with open_verified_bundle(bundle, receipt, expected=expected, release_trial=True) as (repo, result):
                self.assertEqual(run(repo, "rev-parse", "--is-bare-repository"), "true")
                self.assertEqual(run(repo, "rev-parse", "FETCH_HEAD"), expected["candidate_sha"])
                self.assertFalse(result["promotion_authorized"])
            self.assertFalse(repo.exists())

    def test_exact_release_bump_keeps_fork_customization(self):
        with tempfile.TemporaryDirectory() as directory:
            bundle, receipt, expected = build_release_bundle(Path(directory))
            result = inspect_bundle(bundle, receipt, expected=expected, release_trial=True)
            self.assertTrue(result["release_version_only_eligible"])
            self.assertEqual(result["release_version"], "1.14.1")
            self.assertFalse(result["promotion_authorized"])

    def test_same_version_bump_cannot_remove_fork_customization(self):
        with tempfile.TemporaryDirectory() as directory:
            bundle, receipt, expected = build_release_bundle(Path(directory), extra_edit=True)
            with self.assertRaisesRegex(ReleaseTrialBlocked, "Changes extend beyond release fields"):
                inspect_bundle(bundle, receipt, expected=expected, release_trial=True)
