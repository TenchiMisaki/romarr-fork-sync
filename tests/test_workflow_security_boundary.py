"""Policy-level guardrails for staging-only untrusted-source boundaries."""
import unittest
from pathlib import Path

WORKFLOW = Path(__file__).resolve().parents[1] / ".github/workflows/merge-v2-policy.yml"


def jobs():
    data = WORKFLOW.read_text(encoding="utf-8")
    start = data.index("\n  candidate:\n")
    candidate = data[start:data.index("\n  docker-smoke:\n", start)]
    docker = data[data.index("\n  docker-smoke:\n"):data.index("\n  windows-native:\n")]
    windows = data[data.index("\n  windows-native:\n"):data.index("\n  promotion-preflight:\n")]
    preflight = data[data.index("\n  promotion-preflight:\n"):]
    return candidate, docker, windows, preflight


class WorkflowIsolationTests(unittest.TestCase):
    def test_scheduled_candidate_starts_only_for_verified_divergence(self):
        data = WORKFLOW.read_text(encoding="utf-8")
        scheduled = data[data.index("\n  scheduled-source-check:\n"):data.index("\n  policy:\n")]
        self.assertIn('"behind-only"', scheduled)
        self.assertIn('"ahead-only"', scheduled)
        self.assertIn('"diverged"', scheduled)
        self.assertIn('comparison_path = f"/repos/BlizzHacker/romarr/compare/{upstream}...TenchiMisaki:{fork}"', scheduled)
        self.assertIn("comparison = read(comparison_path)", scheduled)
        self.assertNotIn("compare/main...TenchiMisaki:main", scheduled)
        self.assertIn('scan = "true" if relation == "diverged" else "false"', scheduled)
        self.assertIn("needs.scheduled-source-check.outputs.scan == 'true'", data)
        self.assertIn("contents: read", data)
        self.assertNotIn("contents: write", data)
        self.assertNotIn("ROMARR_FORK_TOKEN", data)

    def test_candidate_workflow_has_no_publication_operation(self):
        data = WORKFLOW.read_text(encoding="utf-8").lower()
        self.assertNotIn("git push", data)
        self.assertNotIn('"force": true', data)
        self.assertNotIn("refs/heads/main", data[data.index("\n  candidate:\n"):])

    def test_candidate_execution_is_inside_network_disconnected_container(self):
        candidate, _, _, _ = jobs()
        self.assertIn("docker network disconnect bridge", candidate)
        self.assertIn("docker exec", candidate)
        self.assertIn("--cap-drop ALL --security-opt no-new-privileges", candidate)
        self.assertIn("target=/source,readonly", candidate)
        self.assertLess(candidate.index("docker network disconnect bridge"),
                        candidate.index("docker exec \"$name\" python -m pytest"))
        self.assertNotIn("working-directory: ${{ runner.temp }}/romarr-v2-candidate", candidate)

    def test_full_pytest_run_reports_each_skip_and_reason(self):
        candidate, _, _, _ = jobs()
        version_guard = candidate.index('docker exec "$name" python -c')
        isolated_runs = candidate[version_guard:]
        dependencies = candidate.index('docker exec "$name" python -m pip install')
        self.assertGreater(version_guard, dependencies)
        isolated_runs = isolated_runs[:isolated_runs.index("echo 'PASS: complete tested source")]
        invocations = [line.strip() for line in isolated_runs.splitlines()
                       if 'docker exec "$name" python -m pytest' in line]
        self.assertEqual(len(invocations), 3)
        for invocation in invocations:
            self.assertIn("-rfEs --no-fold-skipped", invocation)
        self.assertIn("v >= (8,3)", isolated_runs)
        self.assertLess(isolated_runs.index("v >= (8,3)"), isolated_runs.index('python -m pytest -q'))

    def test_prepared_candidate_identity_cannot_be_rewritten_by_source_tests(self):
        candidate, _, _, preflight = jobs()
        self.assertIn("id: pin", candidate)
        self.assertLess(candidate.index("id: pin"), candidate.index("docker exec \"$name\" python -m pytest"))
        self.assertIn("steps.pin.outputs.candidate_sha", candidate)
        for name in ("candidate", "tree", "fork", "upstream"):
            self.assertIn("--expected-" + name, preflight)
        self.assertIn("needs.candidate.outputs.candidate_sha", preflight)

    def test_untrusted_consumer_jobs_do_not_checkout_controller(self):
        _, docker, windows, preflight = jobs()
        for job in (docker, windows, preflight):
            self.assertIn("permissions: {}", job)
            self.assertNotIn("actions/checkout@", job)
            self.assertIn("actions/download-artifact@v4", job)

    def test_source_test_image_build_context_excludes_controller_and_candidate(self):
        candidate, _, _, _ = jobs()
        self.assertIn("romarr-v2-trusted-image", candidate)
        self.assertIn('cp "$GITHUB_WORKSPACE/ci/Dockerfile.candidate-tests"', candidate)
        self.assertIn('"$RUNNER_TEMP/romarr-v2-trusted-image"', candidate)
        self.assertIn("romarr-v2-source-tests:staging", candidate)


if __name__ == "__main__":
    unittest.main()
