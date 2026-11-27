"""Read-only classification regression checks. No GitHub network or writes."""
import sys
import unittest
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
from sync import SyncBlocked, classify

A = "a" * 40
B = "b" * 40


def comparison(status, ahead, behind, base=A, common=B):
    return {"status": status, "ahead_by": ahead, "behind_by": behind,
            "base_commit": {"sha": base}, "merge_base_commit": {"sha": common}}


class ClassificationTests(unittest.TestCase):
    def test_identical(self):
        self.assertEqual(classify(A, A, comparison("identical", 0, 0, A, A)), "identical")

    def test_behind_only_fast_forward(self):
        self.assertEqual(classify(A, B, comparison("behind", 0, 2)), "fast-forward")

    def test_verified_ahead_only_is_noop(self):
        self.assertEqual(
            classify(A, B, comparison("ahead", 1, 0, A, A)),
            "ahead-noop",
        )

    def test_ahead_with_unsupported_ancestry_is_blocked(self):
        with self.assertRaises(SyncBlocked):
            classify(A, B, comparison("ahead", 1, 0, A, B))

    def test_ahead_with_invalid_counts_is_blocked(self):
        with self.assertRaises(SyncBlocked):
            classify(A, B, comparison("ahead", 1, 1, A, A))

    def test_boolean_compare_count_is_blocked(self):
        with self.assertRaises(SyncBlocked):
            classify(A, B, comparison("ahead", True, 0, A, A))

    def test_verified_divergence_is_expected_no_write(self):
        self.assertEqual(classify(A, B, comparison("diverged", 1, 2, A, "c" * 40)), "diverged-noop")

    def test_diverged_invalid_merge_base_is_blocked(self):
        for common in (None, "bad", True):
            with self.subTest(common=common), self.assertRaises(SyncBlocked):
                classify(A, B, comparison("diverged", 1, 2, A, common))

    def test_diverged_merge_base_equal_to_either_tip_is_blocked(self):
        for common in (A, B):
            with self.subTest(common=common), self.assertRaises(SyncBlocked):
                classify(A, B, comparison("diverged", 1, 2, A, common))

    def test_diverged_equal_tips_is_blocked(self):
        with self.assertRaises(SyncBlocked):
            classify(A, A, comparison("diverged", 1, 2, A, A))

    def test_false_ancestry_is_blocked(self):
        with self.assertRaises(SyncBlocked):
            classify(A, B, comparison("behind", 0, 2, A, "c" * 40))

    def test_stale_compare_is_blocked(self):
        with self.assertRaises(SyncBlocked):
            classify(A, B, comparison("behind", 0, 2, "c" * 40, B))

    def test_ambiguous_status_is_blocked(self):
        with self.assertRaises(SyncBlocked):
            classify(A, B, comparison("identical", 0, 0))

    def test_wrong_sha_is_blocked(self):
        with self.assertRaises(SyncBlocked):
            classify("bad", B, comparison("behind", 0, 2))

    def test_missing_count_is_blocked(self):
        with self.assertRaises(SyncBlocked):
            classify(A, B, comparison("behind", None, 2))


class ApiRedirectSafetyTests(unittest.TestCase):
    """Verify publisher credentials never follow an HTTP redirect."""

    def test_redirect_handler_rejects_first_hop(self):
        from sync import RejectRedirect
        handler = RejectRedirect()
        original = __import__("urllib.request", fromlist=["Request"]).Request(
            "https://api.github.com/repos/TenchiMisaki/romarr"
        )
        with self.assertRaisesRegex(SyncBlocked, "redirect refused"):
            handler.redirect_request(
                original, None, 302, "Moved", {}, "https://other.example.invalid/steal"
            )

    def test_api_uses_redirect_rejecting_opener(self):
        from unittest import mock
        from sync import api, RejectRedirect
        import urllib.request
        import io
        import json

        class SafeResponse(io.BytesIO):
            status = 200

            def geturl(self):
                return "https://api.github.com/repos/BlizzHacker/romarr"

        opener = mock.Mock()
        opener.open.return_value = SafeResponse(b'{"full_name":"BlizzHacker/romarr"}')
        with mock.patch("urllib.request.build_opener", return_value=opener) as build:
            with mock.patch("urllib.request.urlopen", side_effect=AssertionError("redirect-prone urlopen")):
                result = api("GET", "/repos/BlizzHacker/romarr", "test-only-placeholder")
        self.assertEqual(result, {"full_name": "BlizzHacker/romarr"})
        self.assertIsInstance(build.call_args.args[0], RejectRedirect)
        request = opener.open.call_args.args[0]
        self.assertEqual(request.full_url, "https://api.github.com/repos/BlizzHacker/romarr")
        self.assertEqual(request.get_header("Authorization"), "Bearer test-only-placeholder")

    def test_api_rejects_mismatched_final_url(self):
        from unittest import mock
        from sync import api
        import io

        class WrongResponse(io.BytesIO):
            def geturl(self):
                return "https://redirect.example.invalid/"

        opener = mock.Mock()
        opener.open.return_value = WrongResponse(b"{}")
        with mock.patch("urllib.request.build_opener", return_value=opener):
            with self.assertRaisesRegex(SyncBlocked, "Unexpected GitHub API response URL"):
                api("GET", "/repos/BlizzHacker/romarr", "test-only-placeholder")


class PublicationGateTests(unittest.TestCase):
    """The installed runner must not publish without the approved security gate."""

    def test_enabled_fast_forward_is_blocked_before_write(self):
        from unittest import mock
        import os
        from sync import main

        with mock.patch.dict(os.environ, {
            "GITHUB_REPOSITORY": "TenchiMisaki/romarr-fork-sync",
            "GITHUB_EVENT_NAME": "schedule",
            "ROMARR_FORK_TOKEN": "synthetic-test-token",
            "SYNC_ENABLED": "true",
            "SYNC_DRY_RUN": "false",
        }):
            with mock.patch("sync.get_repository", side_effect=[
                {"full_name": "BlizzHacker/romarr"},
                {"full_name": "TenchiMisaki/romarr"},
            ]):
                with mock.patch("sync.get_head", side_effect=[A, B]):
                    with mock.patch("sync.api", return_value=comparison(
                        "behind", 0, 2, A, B
                    )) as request:
                        with self.assertRaisesRegex(
                            SyncBlocked, "security gate not integrated"
                        ):
                            main()
                        self.assertEqual(request.call_count, 1)
                        self.assertEqual(request.call_args.args[:2], (
                            "GET", f"/repos/BlizzHacker/romarr/compare/{A}...TenchiMisaki:{B}"
                        ))

    def test_unverified_gate_has_no_enabled_write_bypass(self):
        from unittest import mock
        import os
        from sync import main

        for enabled in ("true", "TRUE"):
            with self.subTest(enabled=enabled):
                with mock.patch.dict(os.environ, {
                    "GITHUB_REPOSITORY": "TenchiMisaki/romarr-fork-sync",
                    "GITHUB_EVENT_NAME": "workflow_dispatch",
                    "ROMARR_FORK_TOKEN": "synthetic-test-token",
                    "SYNC_ENABLED": enabled,
                    "SYNC_DRY_RUN": "false",
                }):
                    with mock.patch("sync.get_repository", side_effect=[
                        {"full_name": "BlizzHacker/romarr"},
                        {"full_name": "TenchiMisaki/romarr"},
                    ]):
                        with mock.patch("sync.get_head", side_effect=[A, B]):
                            with mock.patch("sync.api", return_value=comparison(
                                "behind", 0, 2, A, B
                            )) as request:
                                with self.assertRaises(SyncBlocked):
                                    main()
                                self.assertEqual(
                                    [c.args[0] for c in request.call_args_list],
                                    ["GET"],
                                )



class DivergedScheduleSafetyTests(unittest.TestCase):
    """Expected no-write divergence must never bypass identity or stability gates."""

    def test_verified_divergence_is_warning_noop_for_schedule_and_dispatch(self):
        import io
        import os
        from contextlib import redirect_stdout
        from unittest import mock
        from sync import main

        for event in ("schedule", "workflow_dispatch"):
            for enabled in ("true", "false"):
                with self.subTest(event=event, enabled=enabled):
                    env = {
                        "GITHUB_REPOSITORY": "TenchiMisaki/romarr-fork-sync",
                        "GITHUB_EVENT_NAME": event,
                        "ROMARR_FORK_TOKEN": "synthetic-test-token",
                        "SYNC_ENABLED": enabled,
                        "SYNC_DRY_RUN": "false",
                    }
                    with mock.patch.dict(os.environ, env):
                        with mock.patch("sync.get_repository", side_effect=[
                            {"full_name": "BlizzHacker/romarr"},
                            {"full_name": "TenchiMisaki/romarr"},
                        ]):
                            with mock.patch("sync.get_head",
                                            side_effect=[A, B, A, B]) as heads:
                                with mock.patch("sync.api", return_value=comparison(
                                        "diverged", 2, 18, A, "c" * 40)) as req:
                                    output = io.StringIO()
                                    with redirect_stdout(output):
                                        self.assertIsNone(main())
                                    self.assertEqual(heads.call_count, 4)
                                    self.assertEqual(req.call_count, 1)
                                    self.assertEqual(req.call_args.args[0], "GET")
                                    self.assertIn("::warning::", output.getvalue())
                                    self.assertIn("NOT synchronized", output.getvalue())
                                    self.assertIn("ahead 2, behind 18", output.getvalue())

    def test_changed_diverged_ref_fails_closed_without_write(self):
        import os
        from unittest import mock
        from sync import main

        env = {
            "GITHUB_REPOSITORY": "TenchiMisaki/romarr-fork-sync",
            "GITHUB_EVENT_NAME": "schedule",
            "ROMARR_FORK_TOKEN": "synthetic-test-token",
            "SYNC_ENABLED": "true",
            "SYNC_DRY_RUN": "false",
        }
        with mock.patch.dict(os.environ, env):
            with mock.patch("sync.get_repository", side_effect=[
                {"full_name": "BlizzHacker/romarr"},
                {"full_name": "TenchiMisaki/romarr"},
            ]):
                with mock.patch("sync.get_head", side_effect=[A, B, A, "d" * 40]):
                    with mock.patch("sync.api",
                                    return_value=comparison("diverged", 2, 18, A,
                                                            "c" * 40)) as req:
                        with self.assertRaisesRegex(SyncBlocked,
                                                    "diverged refs changed"):
                            main()
                        self.assertEqual(req.call_count, 1)
                        self.assertEqual(req.call_args.args[0], "GET")

    def test_invalid_divergence_does_not_hide_comparison_failure(self):
        with self.assertRaises(SyncBlocked):
            classify(A, B, comparison("diverged", 2, 18, "d" * 40,
                                      "c" * 40))


if __name__ == "__main__":
    unittest.main()
