"""Regression coverage for completed runs with skipped candidate validation."""
import copy
import unittest

from scripts.acceptance_receipts import (
    AcceptanceReceiptBlocked, CANDIDATE_JOB_STEPS, TRANSFER_STEPS,
)
from scripts.read_acceptance_receipt import collect_main_candidate_run
from test_acceptance_receipts import HEAD, fixture


def records(event):
    run, old_jobs = fixture()
    run.update(event=event, head_branch="main", pull_requests=[])
    transfer_job, *transfer_steps = TRANSFER_STEPS[event]
    jobs = []
    for job_id, (name, steps) in enumerate(
        {**CANDIDATE_JOB_STEPS, transfer_job: transfer_steps}.items(), 1001
    ):
        job = dict(old_jobs[0], name=name, id=job_id)
        job['check_run_url'] = old_jobs[0]['check_run_url'].rsplit('/', 1)[0] + f'/{job_id}'
        job['steps'] = [dict(name=step, status='completed', conclusion='success') for step in steps]
        jobs.append(job)
    root = f"/actions/runs/{run['id']}"
    return run['id'], {root: run, f"{root}/attempts/{run['run_attempt']}/jobs?per_page=100": {
        'total_count': len(jobs), 'jobs': jobs,
    }}


class MainCandidateRunTests(unittest.TestCase):
    def test_both_events_require_their_transfer_job(self):
        for event in ('schedule', 'workflow_dispatch'):
            with self.subTest(event=event):
                run_id, responses = records(event)
                result = collect_main_candidate_run(run_id, HEAD, responses.__getitem__)
                self.assertEqual(result['validated_job_count'], 6)
                self.assertFalse(result['publisher_authorized'])
                envelope = list(responses.values())[1]
                envelope['jobs'][-1]['conclusion'] = 'skipped'
                with self.assertRaisesRegex(AcceptanceReceiptBlocked, 'Required candidate job'):
                    collect_main_candidate_run(run_id, HEAD, responses.__getitem__)

    def test_green_job_with_skipped_scan_is_blocked(self):
        run_id, responses = records('schedule')
        candidate = next(job for job in list(responses.values())[1]['jobs'] if job['name'] == 'candidate')
        scan = next(step for step in candidate['steps'] if step['name'].startswith('Scan candidate tree'))
        scan['conclusion'] = 'skipped'
        with self.assertRaisesRegex(AcceptanceReceiptBlocked, 'Scan candidate tree'):
            collect_main_candidate_run(run_id, HEAD, responses.__getitem__)

    def test_wrong_attempt_and_branch_are_blocked(self):
        for record, field, value, message in (
            ('job', 'run_attempt', 2, 'different run attempt'),
            ('run', 'head_branch', 'feature', 'workflow, event, branch or controller head'),
        ):
            with self.subTest(field=field):
                run_id, responses = records('workflow_dispatch')
                run, envelope = responses.values()
                target = run if record == 'run' else envelope['jobs'][0]
                target[field] = value
                with self.assertRaisesRegex(AcceptanceReceiptBlocked, message):
                    collect_main_candidate_run(run_id, HEAD, responses.__getitem__)

    def test_rerun_started_during_collection_is_blocked(self):
        run_id, responses = records('workflow_dispatch')
        run_path = f'/actions/runs/{run_id}'
        reads = iter((responses[run_path], dict(copy.deepcopy(responses[run_path]), run_attempt=2)))

        def read(path):
            return next(reads) if path == run_path else responses[path]

        with self.assertRaisesRegex(AcceptanceReceiptBlocked, 'Run changed'):
            collect_main_candidate_run(run_id, HEAD, read)
