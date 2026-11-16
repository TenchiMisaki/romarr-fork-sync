"""Negative and positive source snapshot gating without network or writes."""
import unittest

from scripts.source_snapshot_gate import (
    FORK, UPSTREAM, SourceEvidenceBlocked,
    validate_stable_source_snapshots,
)

UP = "a" * 40
FO = "b" * 40


def record(repository, sha):
    return {
        "repository": repository,
        "git_sha": sha,
        "rest_ref": "refs/heads/main",
        "rest_sha": sha,
    }


def snapshot(upstream=UP, fork=FO):
    return {
        UPSTREAM: record(UPSTREAM, upstream),
        FORK: record(FORK, fork),
    }


class SourceSnapshotGateTests(unittest.TestCase):
    def test_two_stable_dual_channel_snapshots_are_read_only(self):
        result = validate_stable_source_snapshots([snapshot(), snapshot()])
        self.assertEqual(result["upstream_sha"], UP)
        self.assertEqual(result["fork_sha"], FO)
        self.assertEqual(result["stable_observations"], 2)
        self.assertTrue(result["git_rest_refs_agree"])
        self.assertFalse(result["source_verified_independently"])
        self.assertFalse(result["publisher_authorized"])
        self.assertFalse(result["remote_write"])

    def test_one_snapshot_or_extra_snapshot_blocks(self):
        for value in ([], [snapshot()], [snapshot()] * 3, None, {}):
            with self.subTest(value=value), self.assertRaises(SourceEvidenceBlocked):
                validate_stable_source_snapshots(value)

    def test_independent_channel_disagreement_blocks(self):
        for repository in (UPSTREAM, FORK):
            data = snapshot()
            data[repository]["rest_sha"] = "c" * 40
            with self.subTest(repository=repository), self.assertRaisesRegex(
                    SourceEvidenceBlocked, "disagree"):
                validate_stable_source_snapshots([data, data])

    def test_branch_mismatch_and_invalid_sha_block(self):
        broken = snapshot()
        broken[UPSTREAM]["rest_ref"] = "refs/heads/develop"
        with self.assertRaises(SourceEvidenceBlocked):
            validate_stable_source_snapshots([broken, broken])
        broken = snapshot()
        broken[FORK]["git_sha"] = "not-a-sha"
        with self.assertRaises(SourceEvidenceBlocked):
            validate_stable_source_snapshots([broken, broken])

    def test_motion_between_observations_blocks(self):
        for repository in (UPSTREAM, FORK):
            other = snapshot()
            other[repository]["git_sha"] = "c" * 40
            other[repository]["rest_sha"] = "c" * 40
            with self.subTest(repository=repository), self.assertRaisesRegex(
                    SourceEvidenceBlocked, "moved"):
                validate_stable_source_snapshots([snapshot(), other])

    def test_wrong_repository_identity_and_missing_channel_block(self):
        wrong = snapshot()
        wrong[FORK]["repository"] = UPSTREAM
        with self.assertRaisesRegex(SourceEvidenceBlocked, "identity"):
            validate_stable_source_snapshots([wrong, wrong])
        missing = snapshot()
        del missing[UPSTREAM]["rest_sha"]
        with self.assertRaises(SourceEvidenceBlocked):
            validate_stable_source_snapshots([missing, missing])

    def test_extra_fields_or_unexpected_repository_block(self):
        extra = snapshot()
        extra[FORK]["claimed_approval"] = True
        with self.assertRaises(SourceEvidenceBlocked):
            validate_stable_source_snapshots([extra, extra])
        foreign = snapshot()
        foreign["somebody/else"] = record("somebody/else", "c" * 40)
        with self.assertRaises(SourceEvidenceBlocked):
            validate_stable_source_snapshots([foreign, foreign])

    def test_no_shared_mutation_of_source_snapshots(self):
        original = [snapshot(), snapshot()]
        before = [snapshot(), snapshot()]
        validate_stable_source_snapshots(original)
        self.assertEqual(original, before)


if __name__ == "__main__":
    unittest.main()
