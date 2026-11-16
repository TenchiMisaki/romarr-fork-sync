"""Negative-path tests for API metadata consistency only (no GitHub calls)."""
import copy
import unittest

from scripts.acceptance_receipts import (
    AcceptanceReceiptBlocked, REQUIRED_JOBS, validate_fetched_run_snapshot,
)

HEAD = "a" * 40
BASE = "b" * 40


def fixture():
    run = {
        "id": 9001, "run_attempt": 1,
        "repository": {"full_name": "TenchiMisaki/romarr-fork-sync"},
        "head_repository": {"full_name": "TenchiMisaki/romarr-fork-sync"},
        "path": ".github/workflows/merge-v2-policy.yml",
        "event": "pull_request", "head_sha": HEAD,
        "status": "completed", "conclusion": "success",
        "pull_requests": [{"number": 1, "head": {"sha": HEAD}, "base": {"sha": BASE}}],
    }
    jobs = [{
        "id": 100 + i, "run_id": 9001, "run_attempt": 1,
        "run_url": "https://api.github.com/repos/TenchiMisaki/romarr-fork-sync/actions/runs/9001",
        "check_run_url": f"https://api.github.com/repos/TenchiMisaki/romarr-fork-sync/check-runs/{100+i}",
        "head_sha": HEAD, "name": name,
        "status": "completed", "conclusion": "success",
        "steps": [{"name": "checkout", "status": "completed", "conclusion": "success"},
                  {"name": "run tests", "status": "completed", "conclusion": "success"}],
    } for i, name in enumerate(sorted(REQUIRED_JOBS))]
    return run, jobs


class AcceptanceReceiptTests(unittest.TestCase):
    def test_five_jobs_produce_no_write_consistency_result(self):
        result = validate_fetched_run_snapshot(*fixture(), HEAD)
        self.assertTrue(result["metadata_consistent"])
        self.assertFalse(result["write_performed"])
        self.assertFalse(result["candidate_and_artifacts_independently_verified"])
        self.assertEqual(result["job_count"], 5)

    def test_missing_job_is_not_full_acceptance(self):
        run, jobs = fixture()
        with self.assertRaises(AcceptanceReceiptBlocked):
            validate_fetched_run_snapshot(run, jobs[:-1], HEAD)

    def test_skipped_job_is_not_pass(self):
        run, jobs = fixture()
        jobs[1]["conclusion"] = "skipped"
        with self.assertRaises(AcceptanceReceiptBlocked):
            validate_fetched_run_snapshot(run, jobs, HEAD)

    def test_skipped_step_inside_successful_job_is_not_pass(self):
        run, jobs = fixture()
        jobs[1]["steps"][1]["conclusion"] = "skipped"
        with self.assertRaises(AcceptanceReceiptBlocked):
            validate_fetched_run_snapshot(run, jobs, HEAD)

    def test_duplicate_job_cannot_replace_missing_job(self):
        run, jobs = fixture()
        jobs[-1] = copy.deepcopy(jobs[0])
        jobs[-1]["id"] = 222
        with self.assertRaises(AcceptanceReceiptBlocked):
            validate_fetched_run_snapshot(run, jobs, HEAD)

    def test_duplicate_job_id_blocks(self):
        run, jobs = fixture()
        jobs[1]["id"] = jobs[0]["id"]
        with self.assertRaises(AcceptanceReceiptBlocked):
            validate_fetched_run_snapshot(run, jobs, HEAD)

    def test_wrong_run_identity_blocks(self):
        run, jobs = fixture()
        jobs[0]["run_id"] = 9002
        with self.assertRaises(AcceptanceReceiptBlocked):
            validate_fetched_run_snapshot(run, jobs, HEAD)

    def test_wrong_attempt_blocks(self):
        run, jobs = fixture()
        jobs[0]["run_attempt"] = 2
        with self.assertRaises(AcceptanceReceiptBlocked):
            validate_fetched_run_snapshot(run, jobs, HEAD)

    def test_missing_attempt_on_any_job_blocks(self):
        run, jobs = fixture()
        del jobs[0]["run_attempt"]
        with self.assertRaises(AcceptanceReceiptBlocked):
            validate_fetched_run_snapshot(run, jobs, HEAD)

    def test_different_job_head_blocks(self):
        run, jobs = fixture()
        jobs[0]["head_sha"] = "f" * 40
        with self.assertRaises(AcceptanceReceiptBlocked):
            validate_fetched_run_snapshot(run, jobs, HEAD)

    def test_wrong_job_run_url_blocks(self):
        run, jobs = fixture()
        jobs[0]["run_url"] += "/other"
        with self.assertRaises(AcceptanceReceiptBlocked):
            validate_fetched_run_snapshot(run, jobs, HEAD)

    def test_wrong_check_url_blocks(self):
        run, jobs = fixture()
        jobs[0]["check_run_url"] = jobs[1]["check_run_url"]
        with self.assertRaises(AcceptanceReceiptBlocked):
            validate_fetched_run_snapshot(run, jobs, HEAD)

    def test_stale_controller_head_blocks(self):
        with self.assertRaises(AcceptanceReceiptBlocked):
            validate_fetched_run_snapshot(*fixture(), "c" * 40)

    def test_wrong_pr_head_blocks(self):
        run, jobs = fixture()
        run["pull_requests"][0]["head"]["sha"] = "c" * 40
        with self.assertRaises(AcceptanceReceiptBlocked):
            validate_fetched_run_snapshot(run, jobs, HEAD)

    def test_wrong_pr_number_blocks(self):
        run, jobs = fixture()
        run["pull_requests"][0]["number"] = 2
        with self.assertRaises(AcceptanceReceiptBlocked):
            validate_fetched_run_snapshot(run, jobs, HEAD)

    def test_missing_base_blocks(self):
        run, jobs = fixture()
        run["pull_requests"][0]["base"] = {}
        with self.assertRaises(AcceptanceReceiptBlocked):
            validate_fetched_run_snapshot(run, jobs, HEAD)

    def test_wrong_repository_blocks(self):
        run, jobs = fixture()
        run["repository"]["full_name"] = "other/romarr-fork-sync"
        with self.assertRaises(AcceptanceReceiptBlocked):
            validate_fetched_run_snapshot(run, jobs, HEAD)

    def test_unfinished_workflow_blocks(self):
        run, jobs = fixture()
        run["status"] = "in_progress"
        with self.assertRaises(AcceptanceReceiptBlocked):
            validate_fetched_run_snapshot(run, jobs, HEAD)

    def test_wrong_workflow_path_blocks(self):
        run, jobs = fixture()
        run["path"] = ".github/workflows/romarr-sync.yml"
        with self.assertRaises(AcceptanceReceiptBlocked):
            validate_fetched_run_snapshot(run, jobs, HEAD)

    def test_draft_run_with_skipped_platform_jobs_blocks(self):
        run, jobs = fixture()
        for job in jobs:
            if job["name"] != "policy":
                job["conclusion"] = "skipped"
        with self.assertRaises(AcceptanceReceiptBlocked):
            validate_fetched_run_snapshot(run, jobs, HEAD)

    def test_missing_steps_blocks(self):
        run, jobs = fixture()
        jobs[0]["steps"] = []
        with self.assertRaises(AcceptanceReceiptBlocked):
            validate_fetched_run_snapshot(run, jobs, HEAD)


if __name__ == "__main__":
    unittest.main()
