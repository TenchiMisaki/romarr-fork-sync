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


class CandidateEntryPointTests(unittest.TestCase):
    def test_git_failure_reports_safe_category_without_raw_stderr(self):
        sensitive_stderr = (
            "fatal: unable to access https://user:ghp_secret-token@github.com/repo.git: "
            "Could not resolve host: github.com"
        )
        with mock.patch.object(
            candidate.subprocess, "run",
            return_value=SimpleNamespace(
                stdout="", stderr=sensitive_stderr, returncode=128,
            ),
        ):
            with self.assertRaises(candidate.CandidateBlocked) as caught:
                candidate.run("git", "fetch", "upstream", "a" * 40)
        message = str(caught.exception)
        self.assertIn("remote DNS lookup failed", message)
        self.assertNotIn("ghp_secret-token", message)
        self.assertNotIn("https://", message)

    def test_file_creation_permission_error_is_not_a_lock_failure(self):
        with mock.patch.object(
            candidate.subprocess, "run",
            return_value=SimpleNamespace(
                stdout="", stderr="error: unable to create report.txt: Permission denied",
                returncode=128,
            ),
        ):
            with self.assertRaises(candidate.CandidateBlocked) as caught:
                candidate.run("git", "checkout", "upstream/main")
        self.assertIn("read-only workspace access was denied", str(caught.exception))
        self.assertNotIn("lock", str(caught.exception).casefold())

    def test_git_failure_omits_unrecognized_stderr(self):
        sensitive_stderr = "fatal: opaque failure with token=super-secret-value"
        with mock.patch.object(
            candidate.subprocess, "run",
            return_value=SimpleNamespace(
                stdout="", stderr=sensitive_stderr, returncode=128,
            ),
        ):
            with self.assertRaises(candidate.CandidateBlocked) as caught:
                candidate.run("git", "fetch")
        self.assertIn("no safe diagnostic category recognized", str(caught.exception))
        self.assertNotIn("super-secret-value", str(caught.exception))

    def test_git_timeout_names_operation_without_echoing_process_output(self):
        with mock.patch.object(
            candidate.subprocess, "run",
            side_effect=candidate.subprocess.TimeoutExpired(
                ["git", "fetch"], 7, stderr="token=super-secret-value",
            ),
        ):
            with self.assertRaises(candidate.CandidateBlocked) as caught:
                candidate.run("git", "fetch", timeout=7)
        self.assertEqual(
            str(caught.exception),
            "Read-only candidate command timed out: git after 7s",
        )
        self.assertNotIn("super-secret-value", str(caught.exception))

    def test_git_start_failure_reports_safe_exception_type(self):
        with mock.patch.object(
            candidate.subprocess, "run",
            side_effect=FileNotFoundError("private local path"),
        ):
            with self.assertRaises(candidate.CandidateBlocked) as caught:
                candidate.run("git", "fetch")
        self.assertEqual(
            str(caught.exception),
            "Read-only candidate command could not start: git (FileNotFoundError)",
        )
        self.assertNotIn("private local path", str(caught.exception))

    def test_rest_main_requires_exact_ref_and_rejects_redirects(self):
        url = "https://api.github.com/repos/BlizzHacker/romarr/git/ref/heads/main"
        response = mock.MagicMock()
        response.geturl.return_value = url
        response.status = 200
        response.read.return_value = json.dumps({
            "ref": "refs/heads/main", "object": {"sha": UPSTREAM_SHA},
        }).encode("utf-8")
        context = mock.MagicMock()
        context.__enter__.return_value = response
        opener = mock.Mock()
        opener.open.return_value = context
        with mock.patch.object(candidate.urllib.request, "build_opener", return_value=opener) as build:
            self.assertEqual(
                candidate.read_github_rest_main("BlizzHacker/romarr", "read-only-token"),
                ("refs/heads/main", UPSTREAM_SHA),
            )
        self.assertIsInstance(build.call_args.args[0], candidate.RejectRedirect)
        request = opener.open.call_args.args[0]
        self.assertEqual(request.full_url, url)
        self.assertEqual(request.get_header("Authorization"), "Bearer read-only-token")

    def test_rest_main_rejects_wrong_ref_and_redirect_target(self):
        response = mock.MagicMock()
        response.status = 200
        response.geturl.return_value = "https://api.github.com/repos/BlizzHacker/romarr/git/ref/heads/main"
        response.read.return_value = json.dumps({
            "ref": "refs/heads/backup/main", "object": {"sha": UPSTREAM_SHA},
        }).encode("utf-8")
        context = mock.MagicMock()
        context.__enter__.return_value = response
        opener = mock.Mock()
        opener.open.return_value = context
        with mock.patch.object(candidate.urllib.request, "build_opener", return_value=opener):
            with self.assertRaisesRegex(candidate.CandidateBlocked, "Malformed exact REST"):
                candidate.read_github_rest_main("BlizzHacker/romarr", "token")
        opener.open.side_effect = candidate.CandidateBlocked("GitHub API redirect refused")
        with mock.patch.object(candidate.urllib.request, "build_opener", return_value=opener):
            with self.assertRaisesRegex(candidate.CandidateBlocked, "redirect refused"):
                candidate.read_github_rest_main("BlizzHacker/romarr", "token")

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
                mock.patch.object(candidate, "read_github_rest_main", side_effect=[
                    ("refs/heads/main", UPSTREAM_SHA),
                    ("refs/heads/main", FORK_REST_SHA),
                ]) as rest_read,
            ):
                with self.assertRaisesRegex(
                    candidate.CandidateBlocked, "Git and REST main refs disagree"
                ):
                    candidate.main()

            clone.assert_called_once()
            self.assertEqual(rest_read.call_count, 2)
            self.assertEqual(
                len([args for args in git_history if args[:2] == ("fetch", "--quiet")]),
                2,
            )
            self.assertFalse(any("merge" in args or "checkout" in args for args in git_history))
            self.assertFalse(manifest.exists())


if __name__ == "__main__":
    unittest.main()
