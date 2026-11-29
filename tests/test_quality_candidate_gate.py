import copy
import unittest

from scripts.candidate_validation_routes import LOCAL_REQUIREMENTS, select_checks
from scripts.quality_candidate_gate import JOBS, required_quality_jobs, verify_quality_run
from scripts.windows_candidate_receipt import WindowsCandidateBlocked


class RequiredQualityReceiptTests(unittest.TestCase):
    def setUp(self):
        routes = select_checks([
            "desktop/android/app/build.gradle", "docker-compose.yml",
            "packaging/umbrel/manifest.yml",
        ], LOCAL_REQUIREMENTS)
        self.required = required_quality_jobs(routes)
        self.context = {
            "run_id": 1, "run_attempt": 2, "workflow_id": 3,
            "workflow_sha": "a" * 40, "candidate_sha": "b" * 40, "carrier_sha": "c" * 40,
            "required": self.required,
        }
        fork = {"full_name": "TenchiMisaki/romarr"}
        self.run = {
            "id": 1, "run_attempt": 2, "workflow_id": 3,
            "path": ".github/workflows/fork-sync-quality-candidate.yml",
            "event": "push", "head_branch": "romarr-quality-candidate/" + "b" * 40,
            "head_sha": "c" * 40, "repository": fork, "head_repository": fork,
            "status": "completed", "conclusion": "success",
        }
        self.jobs = [
            {
                "name": name, "run_id": 1, "run_attempt": 2, "head_sha": "c" * 40,
                "status": "completed", "conclusion": "success",
                "labels": ["ubuntu-latest" if name.startswith("Root Compose") else "ubuntu-24.04"],
                "steps": [{"name": step, "conclusion": "success"} for step in JOBS[name]],
            }
            for name in sorted(self.required)
        ]

    def verify(self, jobs):
        return verify_quality_run(
            self.run, {"total_count": len(jobs), "jobs": jobs}, **self.context
        )

    def test_exact_required_jobs_pass(self):
        self.assertNotIn("Hosted Linux regression", self.required)
        self.assertEqual(self.verify(self.jobs)["candidate_sha"], "b" * 40)

    def test_duplicate_nonrequired_checkout_steps_are_accepted(self):
        jobs = copy.deepcopy(self.jobs)
        jobs[0]["steps"].extend([
            {"name": "Run actions/checkout", "conclusion": "success"},
            {"name": "Run actions/checkout", "conclusion": "success"},
        ])
        self.assertEqual(self.verify(jobs)["candidate_sha"], "b" * 40)

    def test_duplicate_required_step_blocks(self):
        jobs = copy.deepcopy(self.jobs)
        jobs[0]["steps"].append(copy.deepcopy(jobs[0]["steps"][0]))
        with self.assertRaises(WindowsCandidateBlocked):
            self.verify(jobs)

    def test_missing_required_job_blocks_even_when_workflow_succeeds(self):
        with self.assertRaises(WindowsCandidateBlocked):
            self.verify(self.jobs[:-1])

    def test_stale_or_skipped_required_job_blocks(self):
        for key, value in (("run_attempt", 1), ("conclusion", "skipped")):
            with self.subTest(key=key):
                jobs = copy.deepcopy(self.jobs)
                jobs[0][key] = value
                with self.assertRaises(WindowsCandidateBlocked):
                    self.verify(jobs)

    def test_missing_android_instrumentation_blocks(self):
        jobs = copy.deepcopy(self.jobs)
        job = next(item for item in jobs if item["name"].startswith("Android"))
        job["steps"].pop()
        with self.assertRaises(WindowsCandidateBlocked):
            self.verify(jobs)


if __name__ == "__main__":
    unittest.main()
