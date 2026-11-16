"""Pure divergence/failure notification decisions; no actual alert delivery."""
import unittest
from scripts.notification_policy import (NotificationBlocked, build_notification,
                                         decide, receipt_transition)

A = "a" * 40
B = "b" * 40
C = "c" * 40

def event(outcome="DIVERGED", fork=A, upstream=B):
    return {"repository": "TenchiMisaki/romarr",
            "fork_sha": fork, "upstream_sha": upstream, "outcome": outcome}

def delivered(ev, epoch=100):
    result=decide(ev, None, epoch)
    return {"fingerprint": result["fingerprint"],
            "last_outcome": ev["outcome"], "alert_delivered": True,
            "alert_epoch": epoch}


class NotificationPolicyTests(unittest.TestCase):
    def test_first_block_alerts(self):
        self.assertEqual(decide(event(), None, 200)["action"], "ALERT")

    def test_same_pair_and_reason_deduplicated(self):
        ev=event()
        self.assertEqual(decide(ev, delivered(ev), 200)["action"], "SUPPRESS_REPEAT")

    def test_changed_upstream_alerts(self):
        ev=event()
        self.assertEqual(decide(event(upstream=C), delivered(ev), 200)["action"], "ALERT")

    def test_changed_fork_alerts(self):
        ev=event()
        self.assertEqual(decide(event(fork=C), delivered(ev), 200)["action"], "ALERT")

    def test_changed_reason_alerts(self):
        ev=event()
        self.assertEqual(decide(event("SECURITY_BLOCKED"),delivered(ev),200)["action"],"ALERT")

    def test_no_delivery_receipt_must_alert(self):
        ev=event()
        old=delivered(ev); old["alert_delivered"]=False
        self.assertEqual(decide(ev, old, 200)["action"], "ALERT")

    def test_six_hour_repeat_is_realert(self):
        ev=event()
        self.assertEqual(decide(ev, delivered(ev), 100+6*3600)["action"],"ALERT")

    def test_clock_rollback_is_realert(self):
        ev=event()
        self.assertEqual(decide(ev, delivered(ev), 50)["action"], "ALERT")

    def test_recovery_once(self):
        ev=event()
        self.assertEqual(decide(event("IDENTICAL"),delivered(ev),200)["action"],"RECOVERY")

    def test_normal_success_no_email(self):
        self.assertEqual(decide(event("AHEAD_NOOP"),None,200)["action"],"NO_ALERT")

    def test_invalid_identity_blocks(self):
        ev=event(); ev["repository"]="Other/romarr"
        with self.assertRaises(NotificationBlocked): decide(ev,None,200)

    def test_invalid_state_blocks(self):
        with self.assertRaises(NotificationBlocked): decide(event(),"str",200)

    def test_missing_epoch_blocks(self):
        with self.assertRaises(NotificationBlocked): decide(event(),None,None)

    def test_non_string_outcomes_raise_declared_exception(self):
        for bad in ([], {}, set(), None):
            with self.subTest(outcome=bad), self.assertRaises(NotificationBlocked):
                decide(event(bad), None, 200)

    def test_unrecognized_error_blocks(self):
        with self.assertRaises(NotificationBlocked): decide(event("WHATEVER"),None,200)


    def test_diverged_is_explicit_alert_outcome(self):
        result = decide(event("DIVERGED"), None, 200)
        self.assertEqual(result["action"], "ALERT")

    def test_diverged_repeat_requires_verified_delivery(self):
        ev = event("DIVERGED")
        previous = delivered(ev, 100)
        self.assertEqual(decide(ev, previous, 200)["action"], "SUPPRESS_REPEAT")
        previous["alert_delivered"] = False
        self.assertEqual(decide(ev, previous, 200)["action"], "ALERT")

    def test_divergence_recovery_is_write_free_success(self):
        prev = delivered(event("DIVERGED"), 100)
        self.assertEqual(
            decide(event("AHEAD_NOOP"), prev, 200)["action"], "RECOVERY"
        )

    def test_legacy_v2_merge_conflict_receipt_is_preserved(self):
        self.assertEqual(
            decide(event("MERGE_CONFLICT"), None, 200)["action"], "ALERT"
        )

    def test_no_sha_unknown_source_still_fails_closed(self):
        with self.assertRaises(NotificationBlocked):
            decide(event("DIVERGED", fork=None), None, 200)


class NotificationReceiptTests(unittest.TestCase):
    def test_alert_delivery_receipt_enables_repeat_dedup(self):
        ev = event()
        choice = decide(ev, None, 100)
        saved = receipt_transition(ev, None, choice, 100, True)
        self.assertTrue(saved["alert_delivered"])
        self.assertEqual(decide(ev, saved, 200)["action"], "SUPPRESS_REPEAT")

    def test_failed_send_never_suppresses(self):
        ev = event()
        choice = decide(ev, None, 100)
        saved = receipt_transition(ev, None, choice, 100, False)
        self.assertIsNone(saved)
        self.assertEqual(decide(ev, saved, 200)["action"], "ALERT")

    def test_recovery_receipt_clears_failure(self):
        failed = event()
        previous = delivered(failed)
        resolved = event("IDENTICAL")
        choice = decide(resolved, previous, 200)
        self.assertEqual(choice["action"], "RECOVERY")
        saved = receipt_transition(resolved, previous, choice, 200, True)
        self.assertFalse(saved["alert_delivered"])
        self.assertEqual(decide(resolved, saved, 300)["action"], "NO_ALERT")

    def test_failed_recovery_retries(self):
        previous = delivered(event())
        resolved = event("IDENTICAL")
        choice = decide(resolved, previous, 200)
        saved = receipt_transition(resolved, previous, choice, 200, False)
        self.assertEqual(decide(resolved, saved, 201)["action"], "RECOVERY")

    def test_suppression_preserves_original_delivery_epoch(self):
        ev = event()
        previous = delivered(ev, 100)
        choice = decide(ev, previous, 200)
        saved = receipt_transition(ev, previous, choice, 200, False)
        self.assertEqual(saved["alert_epoch"], 100)
        self.assertEqual(decide(ev, saved, 100 + 21600)["action"], "ALERT")

    def test_false_delivery_on_no_send_blocks(self):
        ev = event()
        previous = delivered(ev)
        choice = decide(ev, previous, 200)
        with self.assertRaises(NotificationBlocked):
            receipt_transition(ev, previous, choice, 200, True)

    def test_stale_decision_blocks(self):
        ev = event()
        previous = delivered(ev)
        choice = decide(ev, previous, 200)
        with self.assertRaises(NotificationBlocked):
            receipt_transition(event(upstream=C), previous, choice, 200, False)

    def test_missing_boolean_receipt_blocks(self):
        ev = event()
        choice = decide(ev, None, 100)
        with self.assertRaises(NotificationBlocked):
            receipt_transition(ev, None, choice, 100, None)

    def test_boolean_timestamp_blocks(self):
        with self.assertRaises(NotificationBlocked):
            decide(event(), None, True)

    def test_boolean_prior_timestamp_never_suppresses(self):
        ev = event()
        previous = delivered(ev)
        previous["alert_epoch"] = True
        self.assertEqual(decide(ev, previous, 200)["action"], "ALERT")



class NotificationMessageTests(unittest.TestCase):
    """Pure, sanitized event-to-message staging; no transport or receipts."""

    def test_divergence_message_is_actionable_and_source_pinned(self):
        ev = event("DIVERGED")
        rendered = build_notification(ev, None, 200)
        self.assertEqual(rendered["action"], "ALERT")
        self.assertEqual(rendered["fingerprint"], decide(ev, None, 200)["fingerprint"])
        self.assertEqual(rendered["subject"], "ROMarr fork sync blocked: DIVERGED")
        self.assertIn("Fork SHA: " + A, rendered["body"])
        self.assertIn("Upstream SHA: " + B, rendered["body"])
        self.assertIn("do not force-push or auto-merge", rendered["body"])
        self.assertIn("neither delivery nor a ref update", rendered["body"])

    def test_verified_repeat_is_suppressed_without_message(self):
        ev = event("DIVERGED")
        self.assertIsNone(build_notification(ev, delivered(ev, 100), 200))

    def test_failed_delivery_must_retry_with_same_actionable_message(self):
        ev = event("DIVERGED")
        prior = delivered(ev, 100)
        prior["alert_delivered"] = False
        self.assertEqual(build_notification(ev, prior, 200)["action"], "ALERT")

    def test_changed_source_sha_generates_new_alert(self):
        old = event("DIVERGED")
        new = event("DIVERGED", upstream=C)
        rendered = build_notification(new, delivered(old, 100), 200)
        self.assertEqual(rendered["action"], "ALERT")
        self.assertIn("Upstream SHA: " + C, rendered["body"])

    def test_recovery_from_divergence_is_labeled_without_write_claim(self):
        previous = delivered(event("DIVERGED"), 100)
        rendered = build_notification(event("AHEAD_NOOP"), previous, 200)
        self.assertEqual(rendered["action"], "RECOVERY")
        self.assertIn("recovery: AHEAD_NOOP", rendered["subject"])
        self.assertIn("publication-security gate", rendered["body"])
        self.assertNotIn("publisher approved", rendered["body"])

    def test_normal_ahead_only_does_not_generate_notice(self):
        self.assertIsNone(build_notification(event("AHEAD_NOOP"), None, 200))

    def test_invalid_or_unavailable_exact_sha_blocks_formatting(self):
        for missing in (None, "unknown", "a" * 39):
            with self.subTest(missing=missing), self.assertRaises(NotificationBlocked):
                build_notification(event("DIVERGED", fork=missing), None, 200)

    def test_extra_private_details_cannot_leak_into_outbound_message(self):
        ev = event("SECURITY_BLOCKED")
        ev["token"] = "SYNTHETIC-PRIVATE-DO-NOT-ECHO"
        ev["diagnostic"] = "Private operations paths and machine names"
        rendered = build_notification(ev, None, 200)
        self.assertEqual(rendered["action"], "ALERT")
        self.assertNotIn("SYNTHETIC-PRIVATE", rendered["body"])
        self.assertNotIn("machine names", rendered["body"])
        self.assertNotIn("diagnostic", rendered["body"])
        self.assertIn("SECURITY_BLOCKED", rendered["subject"])

    def test_legacy_merge_outcome_never_creates_live_recovery_notice(self):
        old = delivered(event("DIVERGED"), 100)
        with self.assertRaisesRegex(NotificationBlocked, "Unsupported live"):
            build_notification(event("MERGE_VERIFIED"), old, 200)

    def test_unrecognized_outcome_rejected_instead_of_interpolated(self):
        with self.assertRaises(NotificationBlocked):
            build_notification(event("DIVERGED\\nInjected"), None, 200)



if __name__ == "__main__":
    unittest.main()
