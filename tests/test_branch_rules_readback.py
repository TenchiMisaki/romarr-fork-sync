"""Offline negative tests for public-main branch rules readback."""
import copy
import unittest
from scripts.branch_rules_readback import BranchRulesBlocked, inspect_public_main_ruleset


def active_rules():
    return {
        "id": 27294472, "name": "Protect main - prevent force push and deletion",
        "target": "branch", "source_type": "Repository",
        "source": "TenchiMisaki/romarr", "enforcement": "active",
        "conditions": {"ref_name": {"exclude": [], "include": ["refs/heads/main"]}},
        "rules": [{"type": "deletion"}, {"type": "non_fast_forward"}],
        "bypass_actors": [], "current_user_can_bypass": "never",
    }


class RuleReadbackTests(unittest.TestCase):
    def test_active_rules_do_not_prove_complete_protection(self):
        result = inspect_public_main_ruleset(active_rules())
        self.assertEqual(result["active_main_ruleset"], "VERIFIED")
        self.assertEqual(result["classic_protection"], "NOT VERIFIED")
        self.assertFalse(result["publisher_authorized"])
        self.assertFalse(result["write_performed"])

    def test_risky_variations_block(self):
        changes = (
            ("id", 12), ("source", "Someone/romarr"),
            ("source_type", "Organization"), ("target", "tag"),
            ("enforcement", "disabled"), ("current_user_can_bypass", "always"),
            ("bypass_actors", [{"actor_id": 123}]),
            ("rules", [{"type": "deletion"}]),
            ("rules", [{"type": "non_fast_forward"}]),
            ("rules", None),
        )
        for field, value in changes:
            with self.subTest(field=field, value=value):
                r = active_rules()
                r[field] = value
                with self.assertRaises(BranchRulesBlocked):
                    inspect_public_main_ruleset(r)

    def test_mismatched_branch_conditions_block(self):
        for values in (["refs/heads/dev"], ["refs/heads/main", "refs/heads/*"], []):
            with self.subTest(include=values):
                r = active_rules()
                r["conditions"]["ref_name"]["include"] = values
                with self.assertRaises(BranchRulesBlocked):
                    inspect_public_main_ruleset(r)

    def test_unexpected_exclude_blocks(self):
        r = active_rules()
        r["conditions"]["ref_name"]["exclude"] = ["refs/heads/main"]
        with self.assertRaises(BranchRulesBlocked):
            inspect_public_main_ruleset(r)

    def test_classic_protection_never_implies_publish_permission(self):
        result = inspect_public_main_ruleset(active_rules(), classic_protection_verified=True)
        self.assertEqual(result["classic_protection"], "VERIFIED_SEPARATELY")
        self.assertFalse(result["publisher_authorized"])


if __name__ == "__main__":
    unittest.main()
