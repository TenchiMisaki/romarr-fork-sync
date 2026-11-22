"""Focused behavior tests for exact scheduled-acceptance cache reuse."""
import unittest

from scripts.scheduled_acceptance_cache import cache_key, decision


class ScheduledAcceptanceCacheTests(unittest.TestCase):
    def test_key_is_stable_for_the_same_three_revisions(self):
        self.assertEqual(cache_key("a" * 40, "b" * 40, "c" * 40),
                         cache_key("a" * 40, "b" * 40, "c" * 40))

    def test_each_revision_change_invalidates_the_key(self):
        baseline = cache_key("a" * 40, "b" * 40, "c" * 40)
        self.assertNotEqual(baseline, cache_key("d" * 40, "b" * 40, "c" * 40))
        self.assertNotEqual(baseline, cache_key("a" * 40, "d" * 40, "c" * 40))
        self.assertNotEqual(baseline, cache_key("a" * 40, "b" * 40, "d" * 40))

    def test_invalid_sha_fails_closed(self):
        for value in ("", "A" * 40, "a" * 39, "a" * 41, "a" * 39 + "!"):
            with self.subTest(value=value), self.assertRaises(ValueError):
                cache_key(value, "b" * 40, "c" * 40)

    def test_only_exact_scheduled_divergence_hit_skips_acceptance(self):
        self.assertEqual(decision("schedule", "diverged", "true"), (False, True))
        self.assertEqual(decision("schedule", "diverged", ""), (True, False))
        self.assertEqual(decision("schedule", "diverged", "false"), (True, False))

    def test_other_source_relations_do_not_launch_candidate(self):
        for relation in ("identical", "behind-only", "ahead-only"):
            with self.subTest(relation=relation):
                self.assertEqual(decision("schedule", relation, "true"), (False, False))

    def test_non_schedule_events_never_consume_scheduled_cache(self):
        self.assertEqual(decision("pull_request", "diverged", "true"), (False, False))
        self.assertEqual(decision("workflow_dispatch", "diverged", "true"), (False, False))
        self.assertEqual(decision("pull_request", "", ""), (False, False))

    def test_unknown_state_fails_closed(self):
        with self.assertRaises(ValueError):
            decision("schedule", "unknown", "")
        with self.assertRaises(ValueError):
            decision("schedule", "diverged", "unexpected")


if __name__ == "__main__":
    unittest.main()
