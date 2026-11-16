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

    def test_diverged_is_blocked(self):
        with self.assertRaises(SyncBlocked):
            classify(A, B, comparison("diverged", 1, 2))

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


if __name__ == "__main__":
    unittest.main()
