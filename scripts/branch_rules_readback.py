"""Read-only validation of the public ROMarr fork's active branch ruleset.

The result certifies only the inspected ruleset data. Classic branch protection,
required status checks, actual write permission and the allowed mutation are
independent and MUST NOT be inferred from an active ruleset alone.
"""
RULESET_ID = 27294472
REPOSITORY = "TenchiMisaki/romarr"
TARGET = "refs/heads/main"
REQUIRED_RULE_TYPES = frozenset(("deletion", "non_fast_forward"))


class BranchRulesBlocked(ValueError):
    """Ruleset identity or safety conditions could not be established."""


def inspect_effective_main_rules(repo, branch, rules, expected_head):
    """Check public policy against the narrow trial without asserting write access."""
    parent = repo.get("parent") if isinstance(repo, dict) else None
    if (not isinstance(parent, dict) or parent.get("full_name") != "BlizzHacker/romarr"
            or repo.get("full_name") != REPOSITORY or repo.get("default_branch") != "main"
            or repo.get("fork") is not True or repo.get("private") is not False):
        raise BranchRulesBlocked("Public fork identity or parent changed")
    protection = branch.get("protection") if isinstance(branch, dict) else None
    commit = branch.get("commit") if isinstance(branch, dict) else None
    if (not isinstance(protection, dict) or protection.get("enabled") is not False
            or branch.get("name") != "main" or branch.get("protected") is not True
            or not isinstance(commit, dict) or commit.get("sha") != expected_head):
        raise BranchRulesBlocked("Fork main protection summary or expected tip changed")
    checks = protection.get("required_status_checks")
    if (not isinstance(checks, dict) or checks.get("enforcement_level") != "off"
            or checks.get("contexts") != [] or checks.get("checks") != []):
        raise BranchRulesBlocked("Classic required status checks need review")
    if not isinstance(rules, list) or len(rules) != len(REQUIRED_RULE_TYPES):
        raise BranchRulesBlocked("Effective branch rule inventory changed")
    types = set()
    for rule in rules:
        if (not isinstance(rule, dict) or rule.get("ruleset_source") != REPOSITORY
                or rule.get("ruleset_source_type") != "Repository" or rule.get("ruleset_id") != RULESET_ID
                or rule.get("type") not in REQUIRED_RULE_TYPES):
            raise BranchRulesBlocked("Unexpected effective branch protection rule")
        types.add(rule["type"])
    if types != REQUIRED_RULE_TYPES:
        raise BranchRulesBlocked("Expected deletion and non-fast-forward protections are missing")
    return {"effective_fork_branch_rules_match_trial": True, "ruleset_id": RULESET_ID}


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
