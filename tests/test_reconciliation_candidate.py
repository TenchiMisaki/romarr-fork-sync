"""Real temporary-Git integration tests for the no-publish merge builder."""
from pathlib import Path
import importlib.util
import os
import subprocess
import sys
import tempfile
import types
import unittest
from types import SimpleNamespace
from unittest import mock

from scripts.reconciliation_candidate import (
    KNOWN_CONFLICTS, MergeConflict, ReconciliationBlocked, _apply_replacements,
    _git_blob_sha, classify, prepare, require_stable_tips,
)


def git(repo, *args, check=True):
    result = subprocess.run(
        ["git", *args], cwd=repo, text=True, stdout=subprocess.PIPE,
        stderr=subprocess.PIPE, check=False,
    )
    if check and result.returncode:
        raise AssertionError(f"git {args[0]} failed: {result.stderr}")
    return result


def commit(repo, path, content, message):
    target = repo / path
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_bytes(content.encode("utf-8"))
    git(repo, "add", "--", path)
    git(repo, "-c", "user.name=fixture", "-c", "user.email=fixture@example.invalid",
        "commit", "--quiet", "-m", message)
    return git(repo, "rev-parse", "HEAD").stdout.strip()


class ReconciliationCandidateTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.repo = Path(self.temp.name) / "fixture"
        self.repo.mkdir()
        git(self.repo, "init", "--quiet", "--initial-branch=main")
        git(self.repo, "config", "core.autocrlf", "false")
        self.base = commit(self.repo, "base.txt", "base\n", "base")

    def tearDown(self):
        self.temp.cleanup()

    def test_git_child_environment_drops_repository_overrides_and_credentials(self):
        from scripts import reconciliation_candidate as builder
        inherited = {
            "GIT_DIR": "wrong-repository",
            "GIT_CONFIG_COUNT": "1",
            "GIT_CONFIG_KEY_0": "core.sshCommand",
            "GIT_CONFIG_VALUE_0": "unexpected",
            "GITHUB_TOKEN": "synthetic-token",
            "ROMARR_READ_TOKEN": "synthetic-read-token",
        }
        with (mock.patch.dict(os.environ, inherited),
              mock.patch.object(builder.subprocess, "run",
                                return_value=SimpleNamespace(
                                    stdout="", stderr="", returncode=0)) as run):
            builder._run(self.repo, "status")
        child = run.call_args.kwargs["env"]
        for key in inherited:
            self.assertNotIn(key, child)
        self.assertEqual(child["GIT_CONFIG_NOSYSTEM"], "1")
        self.assertEqual(child["GIT_NO_REPLACE_OBJECTS"], "1")

    def divergent_pair(self, fork_content, upstream_content):
        fork = commit(self.repo, "shared.txt" if fork_content else "fork.txt",
                      fork_content or "fork\n", "fork-only")
        git(self.repo, "branch", "fork/main", fork)
        git(self.repo, "checkout", "--quiet", "-b", "upstream/main", self.base)
        upstream = commit(self.repo, "shared.txt" if upstream_content else "upstream.txt",
                          upstream_content or "upstream\n", "upstream-only")
        git(self.repo, "checkout", "--quiet", "main")
        return fork, upstream

    def test_identical_ahead_only_and_behind_only_are_distinct_no_merge_states(self):
        self.assertEqual(classify(self.repo, self.base, self.base), ("identical", self.base))
        ahead = commit(self.repo, "upstream.txt", "upstream\n", "upstream")
        self.assertEqual(classify(self.repo, ahead, self.base)[0], "ahead-noop")
        self.assertEqual(classify(self.repo, self.base, ahead)[0], "fast-forward-only")
        with self.assertRaisesRegex(ReconciliationBlocked, "does not require"):
            prepare(self.repo, self.base, ahead)

    def test_divergent_history_makes_exact_ordered_two_parent_merge_and_keeps_both_histories(self):
        fork, upstream = self.divergent_pair(None, None)
        self.assertEqual(classify(self.repo, fork, upstream), ("merge-candidate", self.base))
        result = prepare(self.repo, fork, upstream)
        self.assertEqual(result["disposition"], "merge-candidate")
        self.assertEqual(result["fork_sha"], fork)
        self.assertEqual(result["upstream_sha"], upstream)
        self.assertEqual(result["remote_write"], "false")
        self.assertEqual(result["promotion_authorized"], "false")
        self.assertEqual(git(self.repo, "rev-list", "--parents", "-n", "1", result["candidate_sha"])
                         .stdout.strip().split(), [result["candidate_sha"], fork, upstream])
        self.assertEqual(git(self.repo, "rev-parse", result["candidate_sha"] + "^{tree}")
                         .stdout.strip(), result["candidate_tree_sha"])
        self.assertEqual(git(self.repo, "merge-base", "--is-ancestor", fork, result["candidate_sha"])
                         .returncode, 0)
        self.assertEqual(git(self.repo, "merge-base", "--is-ancestor", upstream, result["candidate_sha"])
                         .returncode, 0)
        self.assertEqual((self.repo / "fork.txt").read_text(encoding="utf-8"), "fork\n")
        self.assertEqual((self.repo / "upstream.txt").read_text(encoding="utf-8"), "upstream\n")

    def test_conflict_stops_and_does_not_move_source_refs(self):
        fork, upstream = self.divergent_pair("fork version\n", "upstream version\n")
        with self.assertRaisesRegex(MergeConflict, "unreviewed fork/base conflict"):
            prepare(self.repo, fork, upstream)
        self.assertEqual(git(self.repo, "rev-parse", "refs/heads/fork/main").stdout.strip(), fork)
        self.assertEqual(git(self.repo, "rev-parse", "refs/heads/upstream/main").stdout.strip(), upstream)

    def test_exact_reviewed_conflict_uses_upstream_content_and_retains_fork_deadline(self):
        from scripts import reconciliation_candidate as builder
        path = "romarr/chat_providers.py"
        base_content = (
            "def ollama():\n"
            "    for line in _lines(response):\n"
            "        # base implementation\n"
            "def openai():\n"
            "    for chunk in _sse(response):\n"
            "        pass\n"
            "def anthropic():\n"
            "    for event in _sse(response):\n"
            "        pass\n"
        )
        self.base = commit(self.repo, path, base_content, "chat base")
        fork_content = base_content.replace("# base implementation", "# fork customization")
        fork = commit(self.repo, path, fork_content, "fork deadline customization")
        git(self.repo, "branch", "fixture/fork", fork)
        git(self.repo, "checkout", "--quiet", "-b", "fixture/upstream", self.base)
        upstream_content = base_content.replace(
            "# base implementation", "# upstream indexed-fragment implementation"
        )
        upstream_anchor = commit(self.repo, path, upstream_content, "upstream fragment support")
        upstream = commit(self.repo, "future.txt", "ordinary upstream advancement\n",
                          "unrelated upstream update")
        stages = {
            1: git(self.repo, "rev-parse", f"{self.base}:{path}").stdout.strip(),
            2: git(self.repo, "rev-parse", f"{fork}:{path}").stdout.strip(),
            3: git(self.repo, "rev-parse", f"{upstream}:{path}").stdout.strip(),
        }
        spec = {
            "id": "fixture-deadline-resolution-v1",
            "merge_base_sha": self.base,
            "upstream_anchor_sha": upstream_anchor,
            "fork_sha": fork,
            "path": path,
            "stage_blobs": stages,
            "upstream_to_resolved": (
                ("for line in _lines(response):",
                 'for line in _lines(response, cfg.get("_reply_deadline", float("inf"))):'),
                ("for chunk in _sse(response):",
                 'for chunk in _sse(response, cfg.get("_reply_deadline", float("inf"))):'),
                ("for event in _sse(response):",
                 'for event in _sse(response, cfg.get("_reply_deadline", float("inf"))):'),
            ),
            "candidate_adjustments": (
                {
                    "path": "future.txt",
                    "input_blob_sha": _git_blob_sha("ordinary upstream advancement\n"),
                    "resolved_blob_sha": _git_blob_sha("ordinary upstream advancement\nreconciled\n"),
                    "replacements": (("ordinary upstream advancement\n",
                                      "ordinary upstream advancement\nreconciled\n"),),
                },
            ),
        }
        spec["resolved_blob_sha"] = _git_blob_sha(
            _apply_replacements(upstream_content, spec["upstream_to_resolved"])
        )
        with mock.patch.dict(builder.KNOWN_CONFLICTS, {(fork, self.base): spec}):
            result = prepare(self.repo, fork, upstream)
        resolved = (self.repo / path).read_text(encoding="utf-8")
        self.assertEqual(result["resolution_id"], spec["id"])
        self.assertIn("# upstream indexed-fragment implementation", resolved)
        self.assertNotIn("# fork customization", resolved)
        self.assertEqual(resolved.count('cfg.get("_reply_deadline", float("inf"))'), 3)
        self.assertEqual(git(self.repo, "rev-list", "--parents", "-n", "1",
                             result["candidate_sha"]).stdout.strip().split(),
                         [result["candidate_sha"], fork, upstream])
        self.assertEqual((self.repo / "future.txt").read_text(encoding="utf-8"),
                         "ordinary upstream advancement\nreconciled\n")

    def test_reviewed_conflict_resolution_rejects_changed_stage_blobs(self):
        from scripts import reconciliation_candidate as builder
        fork, upstream = self.divergent_pair("fork version\n", "upstream version\n")
        spec = {
            "id": "fixture-resolution-v1",
            "merge_base_sha": self.base,
            "upstream_anchor_sha": upstream,
            "fork_sha": fork,
            "path": "shared.txt",
            "stage_blobs": {1: "0" * 40, 2: "1" * 40, 3: "2" * 40},
            "upstream_to_resolved": (),
        }
        with mock.patch.dict(builder.KNOWN_CONFLICTS, {(fork, self.base): spec}):
            with self.assertRaisesRegex(MergeConflict, "conflict content differs"):
                prepare(self.repo, fork, upstream)

    def test_candidate_adjustment_rejects_changed_input(self):
        target = self.repo / "selection.py"
        target.write_bytes(b"current source\n")
        git(self.repo, "add", "--", "selection.py")
        adjustment = {
            "path": "selection.py",
            "input_blob_sha": "0" * 40,
            "resolved_blob_sha": _git_blob_sha("patched source\n"),
            "replacements": (("current source\n", "patched source\n"),),
        }
        with self.assertRaisesRegex(MergeConflict, "candidate adjustment input changed"):
            from scripts.reconciliation_candidate import _apply_candidate_adjustments
            _apply_candidate_adjustments(self.repo, (adjustment,))
        self.assertEqual(target.read_text(encoding="utf-8"), "current source\n")

    def test_candidate_adjustment_rejects_symlink_target_without_writing_through_it(self):
        from scripts.reconciliation_candidate import _apply_candidate_adjustments
        outside = self.repo.parent / "outside-selection.py"
        outside.write_text("current source\n", encoding="utf-8")
        target = self.repo / "selection.py"
        target.write_bytes(b"current source\n")
        git(self.repo, "add", "--", "selection.py")
        target.unlink()
        target.symlink_to(outside)
        adjustment = {
            "path": "selection.py",
            "input_blob_sha": _git_blob_sha("current source\n"),
            "resolved_blob_sha": _git_blob_sha("patched source\n"),
            "replacements": (("current source\n", "patched source\n"),),
        }
        with self.assertRaisesRegex(MergeConflict, "not a regular file"):
            _apply_candidate_adjustments(self.repo, (adjustment,))
        self.assertEqual(outside.read_text(encoding="utf-8"), "current source\n")
        self.assertEqual(target.resolve(), outside.resolve())

    def test_candidate_adjustment_rejects_symlinked_ancestor_without_writing_through_it(self):
        from scripts.reconciliation_candidate import _apply_candidate_adjustments
        actual_parent = self.repo / "actual-parent"
        actual_parent.mkdir()
        external_target = actual_parent / "selection.py"
        external_target.write_bytes(b"current source\n")
        target = self.repo / "nested" / "selection.py"
        target.parent.mkdir()
        target.write_bytes(b"current source\n")
        git(self.repo, "add", "--", "nested/selection.py")
        target.unlink()
        target.parent.rmdir()
        target.parent.symlink_to(actual_parent, target_is_directory=True)
        adjustment = {
            "path": "nested/selection.py",
            "input_blob_sha": _git_blob_sha("current source\n"),
            "resolved_blob_sha": _git_blob_sha("patched source\n"),
            "replacements": (("current source\n", "patched source\n"),),
        }
        with self.assertRaisesRegex(MergeConflict, "path contains a symlink"):
            _apply_candidate_adjustments(self.repo, (adjustment,))
        self.assertEqual(external_target.read_text(encoding="utf-8"), "current source\n")

    def test_candidate_adjustment_rejects_worktree_crlf_when_index_has_pinned_lf_blob(self):
        from scripts.reconciliation_candidate import _apply_candidate_adjustments
        target = self.repo / "selection.py"
        target.write_bytes(b"current source\n")
        git(self.repo, "add", "--", "selection.py")
        target.write_bytes(b"current source\r\n")
        adjustment = {
            "path": "selection.py",
            "input_blob_sha": _git_blob_sha("current source\n"),
            "resolved_blob_sha": _git_blob_sha("patched source\n"),
            "replacements": (("current source\n", "patched source\n"),),
        }
        with self.assertRaisesRegex(MergeConflict, "worktree differs from its index blob"):
            _apply_candidate_adjustments(self.repo, (adjustment,))
        self.assertEqual(target.read_bytes(), b"current source\r\n")

    def test_candidate_adjustment_applies_to_pinned_lf_blob(self):
        from scripts.reconciliation_candidate import _apply_candidate_adjustments
        target = self.repo / "selection.py"
        target.write_bytes(b"current source\n")
        git(self.repo, "add", "--", "selection.py")
        adjustment = {
            "path": "selection.py",
            "input_blob_sha": _git_blob_sha("current source\n"),
            "resolved_blob_sha": _git_blob_sha("patched source\n"),
            "replacements": (("current source\n", "patched source\n"),),
        }
        _apply_candidate_adjustments(self.repo, (adjustment,))
        self.assertEqual(target.read_bytes(), b"patched source\n")
        entry = git(self.repo, "ls-files", "--stage", "--", "selection.py").stdout
        self.assertIn(_git_blob_sha("patched source\n"), entry)

    def test_candidate_adjustment_noop_requires_matching_output_pin(self):
        from scripts.reconciliation_candidate import _apply_candidate_adjustments
        target = self.repo / "selection.py"
        content = "current source\n"
        target.write_bytes(content.encode("utf-8"))
        git(self.repo, "add", "--", "selection.py")
        adjustment = {
            "path": "selection.py",
            "input_blob_sha": _git_blob_sha(content),
            "resolved_blob_sha": _git_blob_sha("patched source\n"),
            "replacements": (("missing anchor\n", "patched source\n"),),
        }
        with self.assertRaises(MergeConflict):
            _apply_candidate_adjustments(self.repo, (adjustment,))
        self.assertEqual(target.read_bytes(), content.encode("utf-8"))

    def test_candidate_adjustment_noop_rejects_duplicate_anchor(self):
        from scripts.reconciliation_candidate import _apply_candidate_adjustments
        target = self.repo / "selection.py"
        content = "duplicate anchor\nduplicate anchor\n"
        target.write_bytes(content.encode("utf-8"))
        git(self.repo, "add", "--", "selection.py")
        adjustment = {
            "path": "selection.py",
            "input_blob_sha": _git_blob_sha(content),
            "resolved_blob_sha": _git_blob_sha("patched source\n"),
            "replacements": (("duplicate anchor\n", "patched source\n"),),
        }
        with self.assertRaises(MergeConflict):
            _apply_candidate_adjustments(self.repo, (adjustment,))
        self.assertEqual(target.read_bytes(), content.encode("utf-8"))

    def test_candidate_adjustment_noop_accepts_matching_output_pin(self):
        from scripts.reconciliation_candidate import _apply_candidate_adjustments
        target = self.repo / "selection.py"
        content = "patched source\n"
        target.write_bytes(content.encode("utf-8"))
        git(self.repo, "add", "--", "selection.py")
        before = git(self.repo, "write-tree").stdout.strip()
        adjustment = {
            "path": "selection.py",
            "input_blob_sha": _git_blob_sha(content),
            "resolved_blob_sha": _git_blob_sha(content),
            "replacements": (("missing anchor\n", "patched source\n"),),
        }
        self.assertFalse(_apply_candidate_adjustments(self.repo, (adjustment,)))
        self.assertEqual(target.read_bytes(), content.encode("utf-8"))
        self.assertEqual(git(self.repo, "write-tree").stdout.strip(), before)

    def test_candidate_adjustment_noop_enforces_output_pin_with_markers(self):
        from scripts.reconciliation_candidate import _apply_candidate_adjustments
        target = self.repo / "selection.py"
        content = "required behavior is present\nnew upstream detail\n"
        target.write_bytes(content.encode("utf-8"))
        git(self.repo, "add", "--", "selection.py")
        adjustment = {
            "path": "selection.py",
            "resolved_blob_sha": _git_blob_sha("different pinned output\n"),
            "replacements": (("missing anchor\n", "replacement\n"),),
            "required_markers": ("required behavior is present",),
        }
        with self.assertRaises(MergeConflict):
            _apply_candidate_adjustments(self.repo, (adjustment,))
        self.assertEqual(target.read_bytes(), content.encode("utf-8"))

    def test_candidate_adjustment_noop_rejects_duplicate_reviewed_markers(self):
        from scripts.reconciliation_candidate import _apply_candidate_adjustments
        target = self.repo / "selection.py"
        content = "reviewed seam\\nreviewed seam\\naccept condition\\naccept condition\\n"
        target.write_bytes(content.encode("utf-8"))
        git(self.repo, "add", "--", "selection.py")
        adjustment = {
            "path": "selection.py",
            "replacements": (("missing anchor\\n", "patched seam\\n"),),
            "required_markers": ("reviewed seam", "accept condition"),
        }
        with self.assertRaises(MergeConflict):
            _apply_candidate_adjustments(self.repo, (adjustment,))
        self.assertEqual(target.read_bytes(), content.encode("utf-8"))

    def test_candidate_adjustment_rejects_crlf_index_preimage_before_decoding(self):
        from scripts.reconciliation_candidate import _apply_candidate_adjustments
        target = self.repo / "selection.py"
        target.write_bytes(b"current source\r\n")
        git(self.repo, "add", "--", "selection.py")
        adjustment = {
            "path": "selection.py",
            "input_blob_sha": _git_blob_sha("current source\n"),
            "resolved_blob_sha": _git_blob_sha("patched source\n"),
            "replacements": (("current source\n", "patched source\n"),),
        }
        with self.assertRaisesRegex(MergeConflict, "candidate adjustment input changed"):
            _apply_candidate_adjustments(self.repo, (adjustment,))
        self.assertEqual(target.read_bytes(), b"current source\r\n")

    def test_anchor_repair_preserves_unrelated_upstream_changes(self):
        from scripts.reconciliation_candidate import _apply_candidate_adjustments
        target = self.repo / "selection.py"
        target.write_bytes(
            b"upstream helper added\nold behavior seam\nnew upstream logic retained\n"
        )
        git(self.repo, "add", "--", "selection.py")
        adjustment = {
            "path": "selection.py",
            "replacements": (("old behavior seam\n", "new behavior seam\n"),),
            "required_markers": ("new behavior seam\n",),
        }
        self.assertTrue(_apply_candidate_adjustments(self.repo, (adjustment,)))
        resolved = target.read_text(encoding="utf-8")
        self.assertIn("upstream helper added\n", resolved)
        self.assertIn("new upstream logic retained\n", resolved)
        self.assertIn("new behavior seam\n", resolved)
        entry = git(self.repo, "ls-files", "--stage", "--", "selection.py").stdout
        self.assertIn(_git_blob_sha(resolved), entry)

    def test_anchor_repair_is_a_noop_when_upstream_already_satisfies_contract(self):
        from scripts.reconciliation_candidate import _apply_candidate_adjustments
        target = self.repo / "selection.py"
        content = "upstream already enforces the custom behavior\n"
        target.write_bytes(content.encode("utf-8"))
        git(self.repo, "add", "--", "selection.py")
        before = git(self.repo, "write-tree").stdout.strip()
        adjustment = {
            "path": "selection.py",
            "replacements": (("old behavior seam\n", "new behavior seam\n"),),
            "required_markers": ("upstream already enforces the custom behavior",),
        }
        self.assertFalse(_apply_candidate_adjustments(self.repo, (adjustment,)))
        self.assertEqual(target.read_text(encoding="utf-8"), content)
        self.assertEqual(git(self.repo, "write-tree").stdout.strip(), before)

    def test_anchor_repair_blocks_unrecognized_behavior_change(self):
        from scripts.reconciliation_candidate import _apply_candidate_adjustments
        target = self.repo / "selection.py"
        content = "upstream changed the behavior seam\n"
        target.write_bytes(content.encode("utf-8"))
        git(self.repo, "add", "--", "selection.py")
        adjustment = {
            "path": "selection.py",
            "replacements": (("old behavior seam\n", "new behavior seam\n"),),
            "required_markers": ("new behavior seam\n",),
        }
        with self.assertRaisesRegex(MergeConflict, "anchor changed"):
            _apply_candidate_adjustments(self.repo, (adjustment,))
        self.assertEqual(target.read_text(encoding="utf-8"), content)

    def test_clean_merge_applies_reviewed_repair_without_unrelated_conflict(self):
        from scripts import reconciliation_candidate as builder
        self.base = commit(
            self.repo, "selection.py", "def select():\n    return 'old'\n", "selection base"
        )
        fork = commit(self.repo, "fork.txt", "fork customization\n", "fork")
        git(self.repo, "branch", "fixture/fork", fork)
        git(self.repo, "checkout", "--quiet", "-b", "fixture/upstream", self.base)
        upstream = commit(self.repo, "upstream.txt", "upstream feature\n", "upstream")
        git(self.repo, "checkout", "--quiet", "main")
        adjustment = {
            "path": "selection.py",
            "replacements": (("return 'old'\n", "return 'custom'\n"),),
            "required_markers": ("return 'custom'\n",),
        }
        spec = {
            "merge_base_sha": self.base,
            "upstream_anchor_sha": self.base,
            "candidate_adjustments": (adjustment,),
        }
        with mock.patch.dict(builder.KNOWN_CONFLICTS, {(fork, self.base): spec}):
            result = prepare(self.repo, fork, upstream)
        self.assertEqual(result["disposition"], "merge-candidate")
        self.assertIn("return 'custom'", (self.repo / "selection.py").read_text(encoding="utf-8"))
        self.assertTrue((self.repo / "fork.txt").exists())
        self.assertTrue((self.repo / "upstream.txt").exists())
        self.assertEqual(
            git(self.repo, "rev-list", "--parents", "-n", "1", result["candidate_sha"])
            .stdout.strip().split(),
            [result["candidate_sha"], fork, upstream],
        )

    def test_production_repair_uses_behavior_contract_instead_of_whole_file_hashes(self):
        spec = KNOWN_CONFLICTS[(
            "b31743a7fb55613996c4f9156d572fd5314a83bc",
            "465a820905a160d4cd286f1c4c27cfe96335a436",
        )]
        self.assertEqual(spec["upstream_anchor_sha"],
                         "4ac2156027eefe3e714210d94e5e5cae669f4f12")
        adjustment, = spec["candidate_adjustments"]
        self.assertEqual(adjustment["path"], "romarr/selection.py")
        self.assertNotIn("input_blob_sha", adjustment)
        self.assertNotIn("resolved_blob_sha", adjustment)
        self.assertEqual(
            adjustment["required_markers"],
            (
                """pc_other_evidence = (platform is not None and platform.slug == "win"
                         and is_other_release(release)
                         and other_has_rom_evidence(release, platform))""",
                "or pc_category or pc_other_evidence):",
            ),
        )
        self.assertEqual(adjustment["forbidden_markers"], ("or pc_category):",))
        fixture = Path(__file__).parent / "fixtures" / "chat_providers_upstream_4ac2156.py"
        upstream = fixture.read_text(encoding="utf-8")
        self.assertEqual(_git_blob_sha(upstream), spec["stage_blobs"][3])

        resolved = _apply_replacements(upstream, spec["upstream_to_resolved"])

        self.assertEqual(_git_blob_sha(resolved), spec["resolved_blob_sha"])
        self.assertIn("pending: dict[int, dict] = {}", resolved)
        self.assertIn("Provider API keys require HTTPS outside loopback.", resolved)
        self.assertIn('cfg.get("_reply_deadline", float("inf"))', resolved)

    def test_production_stream_parser_accepts_cr_lf_and_split_crlf_sse(self):
        key = (
            "b31743a7fb55613996c4f9156d572fd5314a83bc",
            "465a820905a160d4cd286f1c4c27cfe96335a436",
        )
        fixture = Path(__file__).parent / "fixtures" / "chat_providers_upstream_4ac2156.py"
        spec = KNOWN_CONFLICTS[key]
        resolved = _apply_replacements(fixture.read_text(encoding="utf-8"),
                                       spec["upstream_to_resolved"])
        module_path = Path(self.temp.name) / "resolved_chat_providers.py"
        module_path.write_text(resolved, encoding="utf-8")
        class RequestException(Exception):
            pass

        requests_stub = types.ModuleType("requests")
        requests_stub.RequestException = RequestException
        module_spec = importlib.util.spec_from_file_location("resolved_chat_providers", module_path)
        module = importlib.util.module_from_spec(module_spec)
        with mock.patch.dict(sys.modules, {"requests": requests_stub}):
            module_spec.loader.exec_module(module)

        class Response:
            def __init__(self, chunks):
                self.chunks = chunks

            def iter_content(self, chunk_size=1024):
                return iter(self.chunks)

            def close(self):
                pass

        chunks = [b'data: {"one": 1}\r', b'\ndata: {"two": 2}\rdata: [DONE]\r']
        self.assertEqual(list(module._sse(Response(chunks))), [{"one": 1}, {"two": 2}])
        with self.assertRaisesRegex(module.ProviderError, "reply deadline"):
            list(module._lines(Response([b"late"]), deadline=0))

    def test_stale_or_malformed_live_source_evidence_fails_closed(self):
        other = "f" * 40
        with self.assertRaisesRegex(ReconciliationBlocked, "moved"):
            require_stable_tips(self.base, other, self.base, "e" * 40)
        with self.assertRaisesRegex(ReconciliationBlocked, "malformed"):
            require_stable_tips(self.base, other, "not-a-sha", other)
        with self.assertRaisesRegex(ReconciliationBlocked, "invalid fork"):
            classify(self.repo, "not-a-sha", self.base)


if __name__ == "__main__":
    unittest.main()

