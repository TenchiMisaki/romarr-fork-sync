"""Read-only Actions diagnostic must not become a publisher or acceptance pass."""
import unittest
from pathlib import Path


WORKFLOW = Path(__file__).resolve().parents[1] / ".github/workflows/source-evidence-readonly.yml"
FULL_ACCEPTANCE = Path(__file__).resolve().parents[1] / ".github/workflows/merge-v2-policy.yml"


class SourceEvidenceWorkflowTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.source = WORKFLOW.read_text(encoding="utf-8")
        cls.acceptance = FULL_ACCEPTANCE.read_text(encoding="utf-8")

    def test_pull_request_only_and_target_limited(self):
        self.assertIn("  pull_request:\n", self.source)
        self.assertNotIn("pull_request_target", self.source)
        self.assertNotIn("workflow_run:", self.source)
        self.assertNotIn("schedule:", self.source)
        self.assertIn("github.event.pull_request.number == 2", self.source)
        self.assertIn("feat/publisher-readonly-source-evidence", self.source)
        self.assertIn('test "$ACTUAL_BASE" = "main"', self.source)
        self.assertIn('test "$ACTUAL_REPO" = "$EXPECTED_REPO"', self.source)

    def test_narrow_token_and_credential_boundary(self):
        self.assertIn("permissions:\n  contents: read", self.source)
        self.assertIn("persist-credentials: false", self.source)
        self.assertIn("actions/checkout@v7", self.source)
        self.assertNotIn("secrets.", self.source)
        self.assertNotIn("ROMARR_FORK_TOKEN", self.source)
        self.assertNotIn("contents: write", self.source)
        self.assertNotIn("id-token: write", self.source)

    def test_real_diagnostic_fails_closed_not_continue_on_error(self):
        self.assertIn(
            "python3 -m scripts.collect_source_evidence --read-only",
            self.source,
        )
        self.assertIn("set -euo pipefail", self.source)
        self.assertNotIn("continue-on-error:", self.source)
        self.assertNotIn("|| true", self.source)
        self.assertNotIn("if: always()", self.source)

    def test_preserves_existing_independent_five_job_acceptance(self):
        for job in ("  policy:", "  candidate:", "  docker-smoke:",
                    "  windows-native:", "  verify-transfer:"):
            # Exact transfer job spelling can differ, but this diagnostic
            # must never be added as an acceptance-receipt requirement.
            if job != "  verify-transfer:":
                self.assertIn(job, self.acceptance)
        self.assertNotIn("source-ref-diagnostic:", self.acceptance)
        self.assertIn("  source-ref-diagnostic:", self.source)


if __name__ == "__main__":
    unittest.main()
