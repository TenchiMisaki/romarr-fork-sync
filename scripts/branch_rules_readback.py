"""Read-only validation of the public ROMarr fork's active branch ruleset.

The result certifies only the inspected ruleset data. Classic branch protection,
required status checks, actual write permission and the allowed mutation are
independent and MUST NOT be inferred from an active ruleset alone.
"""
from urllib.parse import urlsplit

RULESET_ID = 27294472
REPOSITORY = "TenchiMisaki/romarr"
TARGET = "refs/heads/main"
REQUIRED_RULE_TYPES = frozenset(("deletion", "non_fast_forward"))


class BranchRulesBlocked(ValueError):
    """Ruleset identity or safety conditions could not be established."""


def inspect_public_main_ruleset(data, classic_protection_verified=False):
    """Check the exact active no-delete/no-force rules, without a network call."""
    if not isinstance(data, dict):
        raise BranchRulesBlocked("Ruleset response missing or malformed")
    if type(data.get("id")) is not int or data["id"] != RULESET_ID:
        raise BranchRulesBlocked("Unexpected ruleset identity")
    if data.get("source") != REPOSITORY or data.get("source_type") != "Repository":
        raise BranchRulesBlocked("Ruleset belongs to a different repository")
    if data.get("target") != "branch" or data.get("enforcement") != "active":
        raise BranchRulesBlocked("Ruleset does not actively enforce branch rules")
    conditions = data.get("conditions")
    refs = conditions.get("ref_name") if isinstance(conditions, dict) else None
    if (not isinstance(refs, dict) or refs.get("include") != [TARGET]
            or refs.get("exclude") != []):
        raise BranchRulesBlocked("Ruleset does not exactly target fork main")
    rules = data.get("rules")
    if not isinstance(rules, list) or not all(isinstance(x, dict) and isinstance(x.get("type"), str) for x in rules):
        raise BranchRulesBlocked("Rule inventory is malformed")
    present = {x["type"] for x in rules}
    if not REQUIRED_RULE_TYPES.issubset(present):
        raise BranchRulesBlocked("Deletion or non-fast-forward protection absent")
    actors = data.get("bypass_actors")
    if not isinstance(actors, list) or actors:
        raise BranchRulesBlocked("Unexpected or unknown bypass actors")
    if data.get("current_user_can_bypass") != "never":
        raise BranchRulesBlocked("Permission to bypass protections is unexpected")
    # A branch ruleset read cannot attest to classic protections, repo access,
    # required checks, or a future write. Never report publisher authorization.
    return {
        "ruleset_id": RULESET_ID,
        "repository": REPOSITORY,
        "branch_ref": TARGET,
        "active_main_ruleset": "VERIFIED",
        "no_delete_no_force": True,
        "bypass_actors": 0,
        "classic_protection": "VERIFIED_SEPARATELY" if classic_protection_verified is True else "NOT VERIFIED",
        "publisher_authorized": False,
        "write_performed": False,
    }
