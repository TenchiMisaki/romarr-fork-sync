"""Actual candidate-builder fork-ref mismatch gate; no network or Git writes."""
import json
import os
from pathlib import Path
import sys
import tempfile
from types import SimpleNamespace
import unittest
from unittest import mock

# The production entry point runs directly as scripts/validate_candidate.py.
# Match that import context without changing its production import contract.
SCRIPTS = str(Path(__file__).resolve().parents[1] / "scripts")
if SCRIPTS not in sys.path:
    sys.path.insert(0, SCRIPTS)
import validate_candidate as candidate


FORK_SHA = "a" * 40
UPSTREAM_SHA = "b" * 40
FORK_REST_SHA = "c" * 40


def response(repository, sha):
    context = mock.MagicMock()
    context.__enter__.return_value.read.return_value = json.dumps({
        "ref": "refs/heads/main", "object": {"sha": sha}
    }).encode("utf-8")
    return context


class CandidateEntryPointTests(unittest.TestCase):
    def test_git_workspace_process_ignores_inherited_repository_overrides(self):
        unsafe = {
            "GIT_DIR": "/wrong/repo",
            "GIT_WORK_TREE": "/wrong/worktree",
            "GIT_INDEX_FILE": "/wrong/index",
            "GIT_COMMON_DIR": "/wrong/common",
            "GIT_OBJECT_DIRECTORY": "/wrong/objects",
            "GIT_ALTERNATE_OBJECT_DIRECTORIES": "/wrong/alternates",
            "GIT_NAMESPACE": "wrong",
            "GIT_CEILING_DIRECTORIES": "/wrong",
        }
        with (mock.patch.dict(os.environ, {**unsafe, "ROMARR_READ_TOKEN": "sensitive"}),
              mock.patch.object(candidate.subprocess, "run",
                  return_value=SimpleNamespace(stdout="", returncode=0)) as call):
            candidate.git(Path("/tmp/synthetic-repo"), "status")
        actual = call.call_args.kwargs["env"]
        for key in unsafe:
            self.assertNotIn(key, actual)
        self.assertNotIn("ROMARR_READ_TOKEN", actual)
        self.assertEqual(actual["GIT_TERMINAL_PROMPT"], "0")
        self.assertEqual(call.call_args.kwargs["cwd"], Path("/tmp/synthetic-repo"))

    def test_remote_main_queries_exact_ref_not_suffix_ambiguous_main(self):
        expected = UPSTREAM_SHA + "\trefs/heads/main\n"
        with mock.patch.object(
            candidate, "git",
            return_value=SimpleNamespace(stdout=expected, returncode=0),
        ) as run_git:
            observed = candidate.read_exact_remote_main(
                Path("/tmp/synthetic-repo"), "upstream"
            )
        self.assertEqual(observed, UPSTREAM_SHA)
        run_git.assert_called_once_with(
            Path("/tmp/synthetic-repo"), "ls-remote", "--exit-code",
            "--heads", "upstream", "refs/heads/main",
        )

    def test_remote_main_rejects_backup_branch_even_if_old_tail_matches(self):
        expected_main = UPSTREAM_SHA + "\trefs/heads/main\n"
        backup = FORK_SHA + "\trefs/heads/backup/cdrive-20260919/main\n"
        for output in (
            "",
            backup,
            backup + expected_main,
            expected_main + backup,
            expected_main + expected_main,
            "not-a-sha\trefs/heads/main\n",
            UPSTREAM_SHA + "\trefs/heads/other\n",
            UPSTREAM_SHA + " refs/heads/main\n",
        ):
            with self.subTest(output=output), mock.patch.object(
                candidate, "git",
                return_value=SimpleNamespace(stdout=output, returncode=0),
            ), self.assertRaises(candidate.CandidateBlocked):
                candidate.read_exact_remote_main(
                    Path("/tmp/synthetic-repo"), "upstream"
                )

    def test_remote_main_invalid_identity_blocks_before_network(self):
        with mock.patch.object(candidate, "git") as called:
            with self.assertRaisesRegex(
                    candidate.CandidateBlocked, "remote identity"):
                candidate.read_exact_remote_main(Path("/tmp/synthetic"), "other")
        called.assert_not_called()

    def test_fast_forward_state_is_explicitly_unsupported(self):
        with self.assertRaisesRegex(candidate.CandidateBlocked, "unsupported"):
            candidate.require_supported_staging_disposition("fast-forward-only")

    def test_two_parent_candidate_remains_supported(self):
        candidate.require_supported_staging_disposition("merge-candidate")

    def test_fork_git_rest_mismatch_blocks_before_merge_or_manifest(self):
        with tempfile.TemporaryDirectory() as root:
            workspace = Path(root) / "candidate"
            manifest = Path(root) / "manifest.json"
            git_history = []

            def fake_git(directory, *args, **kwargs):
                git_history.append(args)
                if args[:2] == ("remote", "add") and args[2:] == ("upstream", candidate.UPSTREAM_URL):
                    return SimpleNamespace(stdout="", returncode=0)
                if args[:2] == ("remote", "get-url"):
                    if args[2] == "fork":
                        return SimpleNamespace(stdout=candidate.FORK_URL + "\n", returncode=0)
                    if args[2] == "upstream":
                        return SimpleNamespace(stdout=candidate.UPSTREAM_URL + "\n", returncode=0)
                if args[:3] == ("ls-remote", "--exit-code", "--heads"):
                    self.assertEqual(args[4], "refs/heads/main")
                    self.assertIn(args[3], ("fork", "upstream"))
                    return SimpleNamespace(
                        stdout=(FORK_SHA if args[3] == "fork" else UPSTREAM_SHA)
                        + "\trefs/heads/main\n",
                        returncode=0,
                    )
                if args[:2] == ("fetch", "--quiet"):
                    return SimpleNamespace(stdout="", returncode=0)
                raise AssertionError("Unexpected Git operation: " + repr(args))

            env = {
                "GITHUB_REPOSITORY": "TenchiMisaki/romarr-fork-sync",
                "RUNNER_OS": "Linux",
                "ROMARR_READ_TOKEN": "synthetic-read-token",
            }
            with (
                mock.patch.dict(os.environ, env),
                mock.patch.object(sys, "argv", [
                    "validate_candidate.py", "--workspace", str(workspace),
                    "--manifest", str(manifest),
                ]),
                mock.patch.object(candidate, "run", return_value=SimpleNamespace(returncode=0)) as clone,
                mock.patch.object(candidate, "git", side_effect=fake_git),
                mock.patch.object(candidate, "ref", side_effect=[FORK_SHA, UPSTREAM_SHA]),
                mock.patch.object(candidate.time, "sleep", return_value=None),
                mock.patch("urllib.request.urlopen", side_effect=[
                    response("BlizzHacker/romarr", UPSTREAM_SHA),
                    response("TenchiMisaki/romarr", FORK_REST_SHA),
                ]) as urlopen,
            ):
                with self.assertRaisesRegex(
                    candidate.CandidateBlocked, "Fork Git and REST main refs disagree"
                ):
                    candidate.main()

            clone.assert_called_once()
            self.assertEqual(urlopen.call_count, 2)
            self.assertEqual(
                len([args for args in git_history if args[:2] == ("fetch", "--quiet")]),
                2,
            )
            self.assertFalse(any("merge" in args or "checkout" in args for args in git_history))
            self.assertFalse(manifest.exists())


if __name__ == "__main__":
    unittest.main()
