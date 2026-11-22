"""Policy-level guardrails for staging-only untrusted-source boundaries."""
import unittest
from pathlib import Path

WORKFLOW = Path(__file__).resolve().parents[1] / ".github/workflows/merge-v2-policy.yml"


def jobs():
    data = WORKFLOW.read_text(encoding="utf-8")
    start = data.index("\n  candidate:\n")
    candidate = data[start:data.index("\n  docker-smoke:\n", start)]
    docker = data[data.index("\n  docker-smoke:\n"):data.index("\n  windows-native:\n")]
    windows = data[data.index("\n  windows-native:\n"):data.index("\n  scheduled-acceptance-cache:\n")]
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
        self.assertIn("scripts/scheduled_acceptance_cache.py", scheduled)
        self.assertIn('os.environ["GITHUB_SHA"]', scheduled)
        self.assertIn("actions/cache/restore@v6", scheduled)
        self.assertIn("lookup-only: true", scheduled)
        self.assertIn("steps.cache.outputs.cache-hit", scheduled)
        self.assertIn("steps.check.outputs.relation == 'diverged'", scheduled)
        self.assertIn("scripts/scheduled_acceptance_cache.py decide", scheduled)
        self.assertIn("needs.scheduled-source-check.outputs.scan == 'true'", data)
        self.assertIn("contents: read", data)
        self.assertNotIn("contents: write", data)
        self.assertNotIn("ROMARR_FORK_TOKEN", data)

    def test_success_marker_requires_all_scheduled_acceptance_jobs(self):
        data = WORKFLOW.read_text(encoding="utf-8")
        cache = data[data.index("\n  scheduled-acceptance-cache:\n"):data.index("\n  promotion-preflight:\n")]
        self.assertIn("github.event_name == 'schedule'", cache)
        self.assertIn("needs.scheduled-source-check.outputs.scan == 'true'", cache)
        for job in ("policy", "candidate", "docker-smoke", "windows-native"):
            self.assertIn(f"needs.{job}.result == 'success'", cache)
        self.assertIn('test "$EXPECTED_FORK" = "$CANDIDATE_FORK"', cache)
        self.assertIn('test "$EXPECTED_UPSTREAM" = "$CANDIDATE_UPSTREAM"', cache)
        self.assertIn("actions/download-artifact@v4", cache)
        verify = cache.index('verified_git_bundle.py" verify')
        marker = cache.index('mkdir -p "$RUNNER_TEMP/romarr-scheduled-acceptance-marker"')
        self.assertLess(verify, marker)
        for identity in ("--expected-candidate", "--expected-tree", "--expected-fork", "--expected-upstream"):
            self.assertIn(identity, cache)
        self.assertIn("actions/cache/save@v6", cache)
        self.assertIn("permissions: {}", cache)
        self.assertIn("cache-mode: none", data.split("\n  windows-native:\n", 1)[1].split("\n  scheduled-acceptance-cache:\n", 1)[0])
        self.assertIn("cache-mode: read", data.split("\n  scheduled-source-check:\n", 1)[1].split("\n  policy:\n", 1)[0])
        self.assertIn("cache-mode: write-only", cache)
        self.assertIn("\ncache-mode: none\n", data)
        self.assertIn("needs.scheduled-source-check.outputs.cache_key", cache)
        self.assertIn("contents: read", data)
        self.assertNotIn("contents: write", data)

    def test_controller_prs_do_not_rebuild_unrelated_application_candidate(self):
        candidate, _, _, _ = jobs()
        self.assertIn("github.event_name == 'workflow_dispatch'", candidate)
        self.assertIn("github.event_name == 'schedule'", candidate)
        self.assertIn("needs.scheduled-source-check.outputs.scan == 'true'", candidate)
        self.assertNotIn("github.event_name == 'pull_request'", candidate)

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
