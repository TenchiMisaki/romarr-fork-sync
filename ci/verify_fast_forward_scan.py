"""Hosted integration proof for the read-only fast-forward scan."""
import hashlib
from pathlib import Path
import subprocess
import tempfile
from unittest.mock import patch

from scripts import sync
from scripts.adjudicate_scan import (
    PLUGIN_DASHBOARD_BLOB, PUBLIC_FIXTURE_BLOB, SOUNDTRACK_BLOB,
)
from scripts.collect_source_evidence import git_env

PUBLIC_TIP = "a875dad8fa533e4283586d778b46a649b3dd98fb"


def git(root, *args):
    return subprocess.check_output(["git", "-C", str(root), *args], env=git_env())


def commit(root, message):
    git(root, "add", "-A")
    git(root, "-c", "user.name=Test fixture", "-c", "user.email=fixture@example.invalid",
        "commit", "-qm", message)
    return git(root, "rev-parse", "HEAD").decode().strip()


def write_fixture(root, public, path, oid):
    if git(public, "rev-parse", f"{PUBLIC_TIP}:tests/{path}").decode().strip() != oid:
        raise RuntimeError("Published fixture identity mismatch")
    (root / "tests" / path).write_bytes(git(public, "cat-file", "blob", oid))


def main():
    with tempfile.TemporaryDirectory(prefix="romarr-hosted-fast-forward-") as folder:
        root = Path(folder)
        public = root / "public"
        public.mkdir()
        git(public, "init", "-q")
        git(public, "fetch", "-q", "--no-tags", "--depth", "1",
            "https://github.com/BlizzHacker/romarr.git", PUBLIC_TIP)
        upstream = root / "upstream"
        upstream.mkdir()
        git(upstream, "init", "-q", "-b", "main")
        (upstream / "tests").mkdir()
        write_fixture(upstream, public, "test_totp.py", PUBLIC_FIXTURE_BLOB)
        write_fixture(upstream, public, "soundtracks_support.py", SOUNDTRACK_BLOB)
        base = commit(upstream, "Baseline")
        fork = root / "fork"
        git(root, "clone", "-q", str(upstream), str(fork))
        write_fixture(upstream, public, "test_plugin_dashboard.py", PLUGIN_DASHBOARD_BLOB)
        (upstream / "fixture.tf").write_text("# Harmless scanner path fixture\n", encoding="utf-8")
        approved = commit(upstream, "Approved fixture")
        replacements = {
            f"https://github.com/{sync.UPSTREAM}.git": str(upstream),
            f"https://github.com/{sync.FORK}.git": str(fork),
        }
        original_run = subprocess.run

        def run_local_sources(args, **kwargs):
            return original_run([replacements.get(arg, arg) for arg in args], **kwargs)

        with patch.object(sync.subprocess, "run", side_effect=run_local_sources):
            evidence = sync.preview_outgoing_history(approved, base)
            assert evidence["secret_scan_passed"] is True
            assert evidence["raw_blobs_verified"] == 2
            assert evidence["historical_paths_verified"] == 1
            assert evidence["remote_write"] is False
            print("PASS: approved fixture and historical path coverage")

            extra = upstream / "synthetic.txt"
            marker = hashlib.sha256(b"independent synthetic rejection case").hexdigest()[:36]
            extra.write_text("history_scan_canary = ghp_" + marker + "\n", encoding="utf-8")
            commit(upstream, "Introduce unapproved synthetic scanner match")
            extra.unlink()
            rejected = commit(upstream, "Remove scanner match from tip")
            try:
                sync.preview_outgoing_history(rejected, base)
            except sync.SyncBlocked as error:
                if "preview failed" not in str(error):
                    raise
                print("PASS: unapproved historical match blocked after removal")
            else:
                raise AssertionError("Unapproved historical match was accepted")
        assert git(fork, "rev-parse", "HEAD").decode().strip() == base
        print("PASS: synthetic fork ref unchanged")


if __name__ == "__main__":
    main()
