"""Read-only transport tests; network and subprocess calls are mocked."""
import io
import subprocess
import unittest
import urllib.request
from urllib.response import addinfourl
from unittest.mock import patch

from scripts.collect_source_evidence import (
    API, EXPECTED_REF, FORK, UPSTREAM, SourceEvidenceBlocked,
    RejectRedirect, collect_two, git_tip, github_json, observe_once, rest_tip,
)


def info(repository):
    return {
        "full_name": repository,
        "default_branch": "main",
        "archived": False,
        "fork": repository == FORK,
        "parent": {"full_name": UPSTREAM} if repository == FORK else None,
    }


def ref(sha):
    return {"ref": EXPECTED_REF, "object": {"type": "commit", "sha": sha}}


class FakeResponse:
    def __init__(self, url, payload, status=200, final_url=None):
        self.url, self.payload, self.status = url, payload, status
        self.final_url = final_url or url

    def __enter__(self):
        return self

    def __exit__(self, *args):
        return False

    def geturl(self):
        return self.final_url

    def read(self, size):
        return self.payload[:size]


class SourceCollectorTests(unittest.TestCase):
    def test_rest_checks_repo_parent_branch_and_exact_ref(self):
        expected = "a" * 40
        def getter(path):
            return info(FORK) if path.endswith(FORK) else ref(expected)
        self.assertEqual(rest_tip(FORK, getter), (EXPECTED_REF, expected))
        def wrong(path):
            response = getter(path)
            if path.endswith(FORK):
                response["parent"] = {"full_name": "other/repo"}
            return response
        with self.assertRaisesRegex(SourceEvidenceBlocked, "Fork-parent"):
            rest_tip(FORK, wrong)

    def test_rest_invalid_ref_type_and_revision_are_rejected(self):
        for value in ("branch", "tag"):
            with self.subTest(value=value):
                def getter(path):
                    return info(UPSTREAM) if path.endswith(UPSTREAM) else {
                        "ref": EXPECTED_REF, "object": {"type": value, "sha": "a" * 40}}
                with self.assertRaises(SourceEvidenceBlocked):
                    rest_tip(UPSTREAM, getter)
        with self.assertRaises(SourceEvidenceBlocked):
            rest_tip("other/repo", lambda path: {})

    def test_git_tip_requires_exact_single_main_ref(self):
        good = b"a" * 40 + b"\trefs/heads/main\n"
        with patch("scripts.collect_source_evidence.subprocess.run",
                   return_value=subprocess.CompletedProcess([], 0, good, b"")) as call:
            self.assertEqual(git_tip(UPSTREAM), "a" * 40)
            args = call.call_args
            self.assertIn("--heads", args.args[0])
            # Git ls-remote tail patterns such as "main" also match
            # refs/heads/topic/main. Pin the exact full advertised ref.
            self.assertEqual(args.args[0][-1], "refs/heads/main")
            self.assertIn("https://github.com/" + UPSTREAM + ".git", args.args[0])
            self.assertNotIn("Authorization", str(args))
            self.assertEqual(args.kwargs["timeout"], 30)
        for output in (b"", good + good,
                       good + b"b" * 40 + b"\trefs/heads/topic/main\n",
                       b"z" * 40 + b"\trefs/heads/main\n",
                       b"a" * 40 + b"\trefs/heads/dev\n", b"not-a-record\n"):
            with self.subTest(output=output), patch(
                    "scripts.collect_source_evidence.subprocess.run",
                    return_value=subprocess.CompletedProcess([], 0, output, b"")):
                with self.assertRaises(SourceEvidenceBlocked):
                    git_tip(FORK)

    def test_git_error_fails_without_fallback(self):
        with patch("scripts.collect_source_evidence.subprocess.run",
                   side_effect=subprocess.TimeoutExpired(["git"], 30)):
            with self.assertRaisesRegex(SourceEvidenceBlocked, "unavailable"):
                git_tip(FORK)

    def test_rest_http_request_has_no_authorization_or_mutation(self):
        endpoint = API + "/repos/" + UPSTREAM
        response = FakeResponse(endpoint, b'{"full_name":"BlizzHacker/romarr"}')
        with patch("scripts.collect_source_evidence.urllib.request.build_opener") as build:
            build.return_value.open.return_value = response
            self.assertEqual(github_json("/repos/" + UPSTREAM)["full_name"], UPSTREAM)
            req = build.return_value.open.call_args.args[0]
            self.assertEqual(req.get_method(), "GET")
            self.assertNotIn("Authorization", req.headers)
            self.assertEqual(build.return_value.open.call_args.kwargs["timeout"], 20)
            self.assertEqual(type(build.call_args.args[0]).__name__, "RejectRedirect")

    def test_rest_redirect_and_malformed_data_fail_closed(self):
        endpoint = API + "/repos/" + FORK
        for response in (
            FakeResponse(endpoint, b"{}", status=403),
            FakeResponse(endpoint, b"{}", final_url="https://other.example/test"),
            FakeResponse(endpoint, b"not-json"),
            FakeResponse(endpoint, b'[]'),
        ):
            with self.subTest(response=response), patch(
                    "scripts.collect_source_evidence.urllib.request.build_opener"
            ) as build:
                build.return_value.open.return_value = response
                with self.assertRaises(SourceEvidenceBlocked):
                    github_json("/repos/" + FORK)

    def test_roundtrip_redirect_chain_is_blocked_before_first_hop(self):
        """A redirect away and back must never pass via final-URL equality."""
        endpoint = API + "/repos/" + UPSTREAM

        class SyntheticRedirects(urllib.request.HTTPSHandler):
            handler_order = 100

            def __init__(self):
                self.visited = []

            def https_open(self, req):
                self.visited.append(req.full_url)
                index = len(self.visited)
                if index < 3:
                    target = ("https://redirect.invalid/temporary"
                              if index == 1 else endpoint)
                    result = addinfourl(io.BytesIO(b""), {"location": target},
                                        req.full_url, code=302)
                    result.msg = "Found"
                else:
                    result = addinfourl(io.BytesIO(b'{"verified":true}'),
                                        {}, req.full_url, code=200)
                    result.msg = "OK"
                return result

        # Show that a normal opener follows two hops back to the original URL.
        unguarded_handler = SyntheticRedirects()
        unguarded = urllib.request.build_opener(
            urllib.request.ProxyHandler({}), unguarded_handler
        )
        with unguarded.open(urllib.request.Request(endpoint), timeout=1) as answer:
            self.assertEqual(answer.geturl(), endpoint)
            self.assertEqual(answer.status, 200)
        self.assertEqual(len(unguarded_handler.visited), 3)

        # Exercise the production no-redirect opener against the same chain.
        guarded_handler = SyntheticRedirects()
        guarded = urllib.request.build_opener(
            urllib.request.ProxyHandler({}),
            RejectRedirect(),
            guarded_handler,
        )
        with patch("scripts.collect_source_evidence.urllib.request.build_opener",
                   return_value=guarded):
            with self.assertRaisesRegex(SourceEvidenceBlocked, "redirect refused"):
                github_json("/repos/" + UPSTREAM)
        self.assertEqual(guarded_handler.visited, [endpoint])

    def test_two_observations_and_no_publication_authority(self):
        a = "a" * 40
        b = "b" * 40
        def once():
            return {
                UPSTREAM: {"repository": UPSTREAM, "git_sha": a,
                           "rest_ref": EXPECTED_REF, "rest_sha": a},
                FORK: {"repository": FORK, "git_sha": b,
                       "rest_ref": EXPECTED_REF, "rest_sha": b},
            }
        calls = []
        result = collect_two(read_once=lambda: (calls.append("read"), once())[1],
                             pause=lambda seconds: calls.append(seconds))
        self.assertEqual(calls, ["read", 2, "read"])
        self.assertTrue(result["git_rest_refs_agree"])
        self.assertFalse(result["publisher_authorized"])
        self.assertFalse(result["source_verified_independently"])

    def test_observe_once_calls_each_channel_for_both_repos(self):
        seen = []
        def g(repo):
            seen.append(("git", repo))
            return "a" * 40
        def r(repo):
            seen.append(("rest", repo))
            return EXPECTED_REF, "a" * 40
        snapshot = observe_once(g, r)
        self.assertEqual(set(snapshot), {UPSTREAM, FORK})
        self.assertEqual(seen, [
            ("git", UPSTREAM), ("rest", UPSTREAM),
            ("git", FORK), ("rest", FORK),
        ])

    def test_publication_attempt_not_exposed(self):
        from scripts import collect_source_evidence as module
        self.assertFalse(hasattr(module, "update_ref"))
        self.assertFalse(hasattr(module, "push"))
        with self.assertRaises(SourceEvidenceBlocked):
            github_json("/user")


if __name__ == "__main__":
    unittest.main()
