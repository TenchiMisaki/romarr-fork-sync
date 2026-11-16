"""Pure notification decision policy for future private ROMarr sync scheduler.

No network, storage, email, or mutation. An eventual scheduler is responsible
for durable, access-controlled state, atomic commit, and alert delivery receipts.
"""
import hashlib
import re

SHA = re.compile(r"^[0-9a-f]{40}$")
# DIVERGED is the selected fast-forward-or-notify condition. Preserve the
# historical MERGE_CONFLICT identifier for existing private v2 receipts/tests;
# no automatic merge publisher is authorized by either outcome.
FAILURES = {"DIVERGED", "SOURCE_MISMATCH", "MERGE_CONFLICT", "SECURITY_BLOCKED",
            "VALIDATION_FAILED", "PERMISSION_DENIED", "PUBLISH_REJECTED"}
SUCCESSES = {"IDENTICAL", "AHEAD_NOOP", "FAST_FORWARD", "MERGE_VERIFIED"}
MAX_SILENCE = 6 * 3600


class NotificationBlocked(ValueError):
    """Unreliable alert input; fail closed without suppressing it."""


def fingerprint(event):
    """Hash exact source SHAs and bounded reason, never private diagnostics."""
    if not isinstance(event, dict):
        raise NotificationBlocked("Event is not a mapping")
    if event.get("repository") != "TenchiMisaki/romarr":
        raise NotificationBlocked("Wrong repository")
    for field in ("fork_sha", "upstream_sha"):
        value = event.get(field)
        if not isinstance(value, str) or not SHA.fullmatch(value):
            raise NotificationBlocked("Invalid exact source SHA")
    outcome = event.get("outcome")
    if not isinstance(outcome, str) or outcome not in FAILURES | SUCCESSES:
        raise NotificationBlocked("Unknown outcome")
    message = "|".join((event["repository"], event["fork_sha"],
                        event["upstream_sha"], outcome))
    return hashlib.sha256(message.encode("ascii")).hexdigest()


def decide(event, previous, now_epoch):
    """Return ALERT, RECOVERY, SUPPRESS_REPEAT, or NO_ALERT.

    Suppression requires an exact verified previous alert delivery receipt,
    matching fingerprint and bounded elapsed interval. Unverified state
    *never* establishes delivery or justifies suppression.
    """
    if type(now_epoch) is not int or now_epoch < 0:
        raise NotificationBlocked("Invalid current UTC epoch")
    token = fingerprint(event)
    outcome = event["outcome"]
    if previous is not None and not isinstance(previous, dict):
        raise NotificationBlocked("Invalid prior state")
    if outcome in SUCCESSES:
        if (previous and previous.get("last_outcome") in FAILURES and
                previous.get("alert_delivered") is True):
            return {"action": "RECOVERY", "fingerprint": token}
        return {"action": "NO_ALERT", "fingerprint": token}
    if not previous:
        return {"action": "ALERT", "fingerprint": token}
    last = previous.get("alert_epoch")
    age = now_epoch - last if type(last) is int else None
    if (previous.get("fingerprint") == token and
            previous.get("last_outcome") == outcome and
            previous.get("alert_delivered") is True and
            age is not None and 0 <= age < MAX_SILENCE):
        return {"action": "SUPPRESS_REPEAT", "fingerprint": token}
    return {"action": "ALERT", "fingerprint": token}


def receipt_transition(event, previous, decision, now_epoch, delivery_confirmed):
    """Return next state after a real alert/recovery delivery attempt.

    Caller must atomically persist returned state only when it is authoritative.
    An unsuccessful delivery never produces a suppression receipt. Pure logic;
    does not send messages, write files, or assert that delivery happened.
    """
    expected = decide(event, previous, now_epoch)
    if not isinstance(decision, dict) or decision != expected:
        raise NotificationBlocked("Decision does not match fresh event/state")
    if type(delivery_confirmed) is not bool:
        raise NotificationBlocked("Delivery result must be explicit boolean")
    action = decision["action"]
    if action in ("ALERT", "RECOVERY"):
        if not delivery_confirmed:
            # Return prior state unchanged: the next invocation must retry.
            return dict(previous) if previous is not None else None
        return {
            "fingerprint": decision["fingerprint"],
            "last_outcome": event["outcome"],
            "alert_delivered": action == "ALERT",
            "alert_epoch": now_epoch,
        }
    if delivery_confirmed:
        raise NotificationBlocked("No email should be recorded for a no-send decision")
    if action == "NO_ALERT":
        # Clear a prior failure upon successful routine operation.
        return {"fingerprint": decision["fingerprint"],
                "last_outcome": event["outcome"],
                "alert_delivered": False, "alert_epoch": now_epoch}
    if action == "SUPPRESS_REPEAT":
        if previous is None:
            raise NotificationBlocked("Cannot suppress without prior delivery")
        return dict(previous)
    raise NotificationBlocked("Unknown transition action")
