"""Offline tests for fixed-host read-only GitHub API acceptance intake."""
import copy
import unittest

from scripts.acceptance_receipts import AcceptanceReceiptBlocked
from scripts.read_acceptance_receipt import collect_run_consistency
from test_acceptance_receipts import HEAD, fixture


def records():
    run, jobs = fixture()
    pr = {
        "number": 1, "state": "open", "merged": False,
        "head": {
            "sha": HEAD, "ref": "feat/validated-upstream-merge-v2",
            "repo": {"full_name": "TenchiMisaki/romarr-fork-sync"},
        },
        "base": {"ref": "main", "repo": {"full_name": "TenchiMisaki/romarr-fork-sync"}},
    }
    return {
        "/actions/runs/9001": run,
        "/actions/runs/9001/attempts/1/jobs?per_page=100": {
            "total_count": 5, "jobs": jobs,
        },
        "/pulls/1": pr,
    }


def execute(records_by_path, sha=HEAD):
    observed = []

    def reader(path):
        observed.append(path)
        return copy.deepcopy(records_by_path[path])

    return collect_run_consistency(9001, sha, read_json=reader), observed


class CollectorTests(unittest.TestCase):
    def test_exact_attempt_and_live_pr_accept_consistent_metadata_only(self):
        receipt, paths = execute(records())
        self.assertEqual(paths, [
            "/actions/runs/9001",
            "/actions/runs/9001/attempts/1/jobs?per_page=100",
            "/pulls/1",
        ])
        self.assertTrue(receipt["job_inventory_complete_for_attempt"])
        self.assertFalse(receipt["publisher_authorized"])
        self.assertEqual(receipt["independent_source_artifact_review"], "NOT VERIFIED")

    def test_missing_reader_blocks(self):
        with self.assertRaises(AcceptanceReceiptBlocked):
            collect_run_consistency(9001, HEAD)

    def test_stale_live_head_blocks(self):
        data = records()
        data["/pulls/1"]["head"]["sha"] = "f" * 40
        with self.assertRaises(AcceptanceReceiptBlocked):
            execute(data)

    def test_changed_live_branch_blocks(self):
        data = records()
        data["/pulls/1"]["head"]["ref"] = "main"
        with self.assertRaises(AcceptanceReceiptBlocked):
            execute(data)

    def test_wrong_live_repository_blocks(self):
        data = records()
        data["/pulls/1"]["head"]["repo"]["full_name"] = "other/romarr-fork-sync"
        with self.assertRaises(AcceptanceReceiptBlocked):
            execute(data)

    def test_closed_pr_blocks(self):
        data = records()
        data["/pulls/1"]["state"] = "closed"
        with self.assertRaises(AcceptanceReceiptBlocked):
            execute(data)

    def test_truncated_jobs_page_blocks(self):
        data = records()
        data["/actions/runs/9001/attempts/1/jobs?per_page=100"]["total_count"] = 6
        with self.assertRaises(AcceptanceReceiptBlocked):
            execute(data)

    def test_oversized_job_inventory_blocks(self):
        data = records()
        data["/actions/runs/9001/attempts/1/jobs?per_page=100"]["total_count"] = 101
        with self.assertRaises(AcceptanceReceiptBlocked):
            execute(data)

    def test_wrong_run_attempt_job_blocks(self):
        data = records()
        data["/actions/runs/9001/attempts/1/jobs?per_page=100"]["jobs"][0]["run_attempt"] = 2
        with self.assertRaises(AcceptanceReceiptBlocked):
            execute(data)

    def test_skipped_platform_job_blocks_even_with_success_run(self):
        data = records()
        data["/actions/runs/9001/attempts/1/jobs?per_page=100"]["jobs"][0]["conclusion"] = "skipped"
        with self.assertRaises(AcceptanceReceiptBlocked):
            execute(data)

    def test_wrong_base_blocks(self):
        data = records()
        data["/pulls/1"]["base"]["ref"] = "development"
        with self.assertRaises(AcceptanceReceiptBlocked):
            execute(data)

    def test_invalid_run_id_blocks_without_read(self):
        with self.assertRaises(AcceptanceReceiptBlocked):
            collect_run_consistency(-1, HEAD, read_json=lambda path: None)


if __name__ == "__main__":
    unittest.main()
