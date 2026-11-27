"""Exercise the actual candidate identity step without live GitHub refs."""

import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import textwrap
import unittest


class CandidateIdentityWorkflowTest(unittest.TestCase):
    def test_caught_up_fork_leaves_candidate_outputs_empty(self):
        workflow = Path(__file__).resolve().parents[1] / ".github/workflows/merge-v2-policy.yml"
        step = workflow.read_text(encoding="utf-8").split(
            "      - name: Pin prepared candidate identity before untrusted source execution\n", 1
        )[1].split("      - name:", 1)[0]
        script = textwrap.dedent(
            step.split("python3 - <<'PY'\n", 1)[1].rsplit("\n          PY", 1)[0]
        )
        fork, upstream, tree = "a" * 40, "b" * 40, "c" * 40
        caught_up = {
            "disposition": "ahead-noop",
            "source_rechecked_at": "2026-11-27T07:00:00+00:00",
            "candidate_sha": fork,
            "candidate_tree_sha": tree,
            "fork_sha": fork,
            "upstream_sha": upstream,
            "merge_base_sha": upstream,
            "remote_write": False,
            "promotion_authorized": False,
        }
        cases = (
            ("caught-up fork", {}, 0, ""),
            ("identical refs", {"disposition": "identical", "upstream_sha": fork, "merge_base_sha": fork}, 0, ""),
            ("unverified source", {"source_rechecked_at": None}, 1, ""),
            ("inconsistent ancestry", {"merge_base_sha": fork}, 1, ""),
            ("unsupported disposition", {"disposition": "fast-forward-only"}, 1, ""),
            ("publication authority", {"promotion_authorized": True}, 1, ""),
            ("merge candidate", {"disposition": "merge-candidate"},
             0, f"candidate_sha={fork}\ncandidate_tree_sha={tree}\nfork_sha={fork}\nupstream_sha={upstream}\n"),
        )
        with tempfile.TemporaryDirectory() as directory:
            manifest = Path(directory) / "romarr-v2-manifest.json"
            output = Path(directory) / "outputs"
            for name, overrides, status, expected_outputs in cases:
                with self.subTest(name=name):
                    manifest.write_text(json.dumps(caught_up | overrides), encoding="utf-8")
                    output.write_text("", encoding="utf-8")
                    result = subprocess.run(
                        [sys.executable, "-c", script],
                        env=os.environ | {"RUNNER_TEMP": directory, "GITHUB_OUTPUT": str(output)},
                        capture_output=True, text=True, timeout=10,
                    )
                    self.assertEqual(result.returncode, status, result.stderr)
                    self.assertEqual(output.read_text(encoding="utf-8"), expected_outputs)
