"""Same-failure email suppression: deterministic, no side effects."""
import unittest
from scripts.notification_policy import NotificationBlocked, decide

A = "a" * 40
B = "b" * 40
C = "c" * 40

def event(outcome="MERGE_CONFLICT", fork=A, upstream=B):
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

    def test_unrecognized_error_blocks(self):
        with self.assertRaises(NotificationBlocked): decide(event("WHATEVER"),None,200)


if __name__ == "__main__":
    unittest.main()
