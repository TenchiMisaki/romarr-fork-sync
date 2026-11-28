from pathlib import Path
from unittest.mock import patch, Mock

import pytest
from scripts import run_vm_sync_preflight as pub
from scripts import windows_candidate_gate as gate
from scripts.windows_candidate_receipt import REQUIRED_STEPS, DESKTOP, INSTALLER_UPLOAD, WORKFLOW_ID, WORKFLOW_PATH, REPOSITORY, WindowsCandidateBlocked

def test_failed_windows_attempt_does_not_block_a_verified_rerun(tmp_path):
    work = tmp_path / "work"
    state = tmp_path / "state"
    work.mkdir(mode=0o700)
    state.mkdir(mode=0o700)
    receipt = dict(fork_sha="a"*40, upstream_sha="b"*40, candidate_sha="c"*40, candidate_tree_sha="d"*40)
    carrier = "e"*40
    run = dict(id=81, run_attempt=1, workflow_id=WORKFLOW_ID, path=WORKFLOW_PATH,
               event="push", head_branch="romarr-windows-candidate/"+receipt["candidate_sha"], head_sha=carrier,
               repository={"full_name": REPOSITORY}, head_repository={"full_name": REPOSITORY},
               status="completed", conclusion="failure")

    def jobs(attempt):
        result = []
        for name, required in REQUIRED_STEPS.items():
            steps = [dict(name=s, status="completed", conclusion="success") for s in required]
            if name == DESKTOP:
                steps.append(dict(name=INSTALLER_UPLOAD, status="completed", conclusion="skipped"))
            result.append(dict(name=name, steps=steps, run_id=81, run_attempt=attempt,
                               head_sha=carrier, status="completed", conclusion="success", labels=["windows-latest"]))
        return {"jobs": result, "total_count": len(result)}

    def request(path):
        if path.startswith("/actions/workflows/"):
            return {"workflow_runs": [run], "total_count": 1}
        return jobs(int(path.split("/attempts/")[1].split("/")[0]) - int(stale_jobs))

    stale_jobs = False
    stage = Mock(return_value=carrier)
    def verify(*args):
        return gate.verify_or_start_windows(*args, request=request, stage=stage)

    expected_tag = f"refs/tags/romarr-windows-candidate/{receipt['candidate_sha']}"
    observed_tag = ""

    def git_response(_repo, _work, *args):
        if "ls-remote" in args:
            assert args[-1] == expected_tag
            return observed_tag
        return gate.WORKFLOWS_TREE

    context = dict(local_publication_scope=True)
    def publish():
        return pub.publish_local_candidate(work, work, receipt, context, state, Path("no-live-credential"), True)

    with patch.object(gate, "_git", side_effect=git_response), \
         patch.object(pub, "verify_or_start_windows", side_effect=verify), \
         patch.object(pub, "packaging_changed", return_value=False), \
         patch.object(pub, "verify_public_source_agreement"), \
         patch.object(pub, "read_destination_rules"), \
         patch.object(pub, "_push_one_ref") as push, \
         patch.object(pub, "observe_published_fork", return_value={
             "head":receipt["candidate_sha"], "tree":receipt["candidate_tree_sha"],
             "parents":[receipt["fork_sha"], receipt["upstream_sha"]]}):
        assert publish()["publication"] == "waiting-for-windows-candidate"
        with pytest.raises(WindowsCandidateBlocked, match="validation tag is missing or changed"):
            publish()
        push.assert_not_called()
        observed_tag = f"{carrier}\t{expected_tag}"
        try: publish()
        except WindowsCandidateBlocked as error:
            assert "has not succeeded" in str(error), error
            print("PASS: failed exact Windows run blocks main publication:", error)
        else: raise AssertionError("failed run was accepted")
        push.assert_not_called()
        stage.assert_called_once()
        assert not (state / ("a"*40 + "-" + "b"*40)).exists()
        run.update(run_attempt=2, conclusion="success")
        stale_jobs = True
        try: publish()
        except WindowsCandidateBlocked as error:
            assert "Invalid Windows result" in str(error), error
            push.assert_not_called()
            print("PASS: attempt 1 results cannot satisfy attempt 2")
        else: raise AssertionError("stale jobs were accepted")
        stale_jobs = False
        try:
            result=publish()
        except WindowsCandidateBlocked as error:
            push.assert_not_called()
            print("FINDING: a valid same-run retry was rejected:", error)
            raise AssertionError("valid rerun rejected") from error
        else:
            assert result["publication"] == "verified-direct-update", result
            push.assert_called_once()
            assert publish()["publication"] == "previous-attempt-needs-readback"
            push.assert_called_once()
            stage.assert_called_once()
            print("PASS: same carrier recovered on attempt 2 and wrote exactly once")
