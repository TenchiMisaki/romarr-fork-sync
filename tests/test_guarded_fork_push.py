"""Exercise non-force expected-tip checks on disposable bare Git repositories."""
import json
from pathlib import Path
import tempfile
import unittest

from scripts.guarded_fork_push import _push_one_ref
from test_release_trial import build_release_bundle
from test_verified_git_bundle import run


class GuardedForkPushTests(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        root = Path(directory.name)
        bundle, receipt, _ = build_release_bundle(root)
        self.evidence = json.loads(receipt.read_text())
        self.source = root / "source.git"
        self.remote = root / "remote.git"
        for repo in (self.source, self.remote):
            run(root, "init", "--bare", str(repo))
            run(repo, "fetch", str(bundle), "refs/heads/verified-v2-candidate")

    def _push(self, old):
        return _push_one_ref(self.source, str(self.remote), self.evidence["candidate_sha"], old,
                             self.evidence["upstream_sha"], self.evidence["candidate_tree_sha"])

    def test_moves_the_target_from_the_exact_old_fork_to_candidate(self):
        old = self.evidence["fork_sha"]
        run(self.remote, "update-ref", "refs/heads/main", old)
        result = self._push(old)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(run(self.remote, "rev-parse", "refs/heads/main"), self.evidence["candidate_sha"])

    def test_refuses_a_changed_remote_even_when_git_could_fast_forward(self):
        other = self.evidence["upstream_sha"]
        run(self.remote, "update-ref", "refs/heads/main", other)
        self.assertNotEqual(self._push(self.evidence["fork_sha"]).returncode, 0)
        self.assertEqual(run(self.remote, "rev-parse", "refs/heads/main"), other)
