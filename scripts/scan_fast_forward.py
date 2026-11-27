"""Read-only secret scans for a pinned fast-forward dry run."""
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile

from scripts.materialize_history_blobs import export
from scripts.materialize_history_paths import export_paths
from scripts.verify_history_scan import verify

IMAGE = "ghcr.io/gitleaks/gitleaks:v8.30.1@sha256:b109bc5f8f76a38196a3e413704fc5b9e3c32360bce4e4b603bd6f45b3721dbb"
CONTROLLER = Path(__file__).resolve().parents[1]


def scan(source, base, head):
    """Scan the exact checkout and all outgoing blobs without publication authority."""
    # The scanner gets no publishing token, checkout credentials, or network.
    env = {"PATH": os.environ.get("PATH", ""), "HOME": "/nonexistent"}
    with tempfile.TemporaryDirectory(prefix="romarr-ff-scan-") as directory:
        scratch = Path(directory)
        trusted = scratch / "trusted"
        trusted.mkdir()
        shutil.copyfile(CONTROLLER / "ci/gitleaks-trusted.toml", trusted / "config.toml")
        (trusted / ".gitleaksignore").touch()
        reports = scratch / "reports"
        reports.mkdir()

        def scan_directory(name, path):
            report = reports / (name + ".json")
            result = subprocess.run([
                "docker", "run", "--rm", "--network", "none", "--read-only",
                "-v", f"{path}:/source:ro", "-v", f"{reports}:/report",
                "-v", f"{trusted}:/trusted:ro", IMAGE, "dir", "--redact",
                "--config", "/trusted/config.toml", "--gitleaks-ignore-path", "/trusted",
                "--ignore-gitleaks-allow", "--report-format", "json",
                "--report-path", f"/report/{report.name}", "/source",
            ], env=env, input=b"", capture_output=True, timeout=120)
            if result.returncode not in (0, 1):
                raise ValueError("Trusted scanner did not complete")
            if result.returncode == 1 and not report.is_file():
                raise ValueError("Trusted scanner findings report missing")
            return report, result.returncode

        tree_report, tree_exit = scan_directory("tree", Path(source).resolve())
        tree = subprocess.run([
            sys.executable, "-m", "scripts.adjudicate_scan",
            "--source", str(source), "--report", str(tree_report),
            "--scanner-exit", str(tree_exit),
        ], cwd=CONTROLLER, env=env, input=b"", capture_output=True, timeout=60)
        if tree.returncode != 0:
            raise ValueError("Outgoing tree contains an unapproved finding or invalid scan evidence")

        blobs = scratch / "blobs"
        inventory = scratch / "inventory.json"
        export(source, base, head, blobs, inventory)
        paths = scratch / "paths"
        path_inventory = scratch / "paths.json"
        export_paths(source, base, head, blobs, inventory, paths, path_inventory)
        counts = {}
        for name, location, manifest in (("raw", blobs, inventory), ("paths", paths, path_inventory)):
            listed = json.loads(manifest.read_text(encoding="utf-8"))
            if not listed["blobs"]:
                counts[name] = verify(listed, [], 0)
            else:
                report, exit_code = scan_directory(name, location)
                findings = json.loads(report.read_text(encoding="utf-8")) if report.exists() else []
                counts[name] = verify(listed, findings, exit_code)
        return {"secret_scan_passed": True, "raw_blobs_verified": counts["raw"],
                "historical_paths_verified": counts["paths"]}
