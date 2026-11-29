import os
import subprocess
import tempfile
import unittest
from pathlib import Path

from scripts.candidate_validation_routes import (
    LOCAL_REQUIREMENTS,
    checks_for_candidate,
    select_checks,
)


class ValidationRouteTests(unittest.TestCase):
    def test_docs_only_preserves_baseline(self):
        routes = select_checks(["README.md"], LOCAL_REQUIREMENTS)
        self.assertEqual((routes.linux, routes.docker), ("local", "local"))
        self.assertTrue(routes.security and routes.windows)
        self.assertFalse(routes.android or routes.compose or routes.nas or routes.packaging)

    def test_docker_only_keeps_linux_local(self):
        routes = select_checks(["Dockerfile.browser.dockerignore"], LOCAL_REQUIREMENTS)
        self.assertEqual((routes.linux, routes.docker), ("local", "hosted"))
        self.assertTrue(routes.compose)
        self.assertFalse(routes.android or routes.nas)

    def test_dependencies_select_hosted_linux_and_docker(self):
        routes = select_checks(["requirements-dev.txt"], LOCAL_REQUIREMENTS)
        self.assertEqual((routes.linux, routes.docker), ("hosted", "hosted"))
        self.assertTrue(routes.android and routes.compose)

    def test_hosted_dependencies_remain_supported_after_landing(self):
        for dependency_blob in ("c" * 40, None):
            with self.subTest(blob=dependency_blob):
                routes = select_checks(["README.md"], dependency_blob)
                self.assertEqual((routes.linux, routes.docker), ("hosted", "hosted"))

    def test_android_and_compose_use_independent_inputs(self):
        self.assertTrue(select_checks(["desktop/android/app/build.gradle"], LOCAL_REQUIREMENTS).android)
        self.assertFalse(select_checks(["docker-compose.yml"], LOCAL_REQUIREMENTS).android)
        self.assertTrue(select_checks(["docker-compose.yml"], LOCAL_REQUIREMENTS).compose)
        self.assertTrue(select_checks(["romarr/api.py"], LOCAL_REQUIREMENTS).android)

    def test_tagged_workflow_file_triggers_android_and_compose_checks(self):
        android = select_checks([".github/workflows/fork-sync-quality-candidate.yml"], LOCAL_REQUIREMENTS)
        compose = select_checks([".github/workflows/fork-sync-quality-candidate.yml"], LOCAL_REQUIREMENTS)
        self.assertTrue(android.android)
        self.assertTrue(compose.compose)

    def test_nas_workflow_and_additional_packaging_targets(self):
        routes = select_checks([
            ".github/workflows/fork-nas-smoke.yml",
            "packaging/umbrel/umbrel-app.yml",
            "packaging/truenas/custom-app.yaml",
            "packaging/casaos/Apps/ROMarr/docker-compose.yml",
            "packaging/next-platform/manifest.yaml",
            "packaging/README.md",
        ], LOCAL_REQUIREMENTS)
        self.assertTrue(routes.nas)
        self.assertEqual(routes.packaging, ("casaos", "next-platform", "truenas", "umbrel"))
        self.assertTrue(select_checks(["packaging/synology/spk/test.sh"], LOCAL_REQUIREMENTS).nas)

    def test_invalid_blob_and_absolute_path_are_rejected(self):
        with self.assertRaises(ValueError):
            select_checks([], "unknown")
        with self.assertRaises(ValueError):
            select_checks(["/packaging/truenas/custom-app.yaml"], LOCAL_REQUIREMENTS)


class GitRoutingTests(unittest.TestCase):
    def setUp(self):
        self.scratch = tempfile.TemporaryDirectory()
        self.addCleanup(self.scratch.cleanup)
        self.repo = Path(self.scratch.name)
        self.git("init", "-q")
        (self.repo / "requirements.txt").write_text("fixture==1\n")
        (self.repo / "docker-compose.yml").write_text("services: {}\n")
        self.fork = self.commit("base")

    def git(self, *args):
        return subprocess.check_output(
            ["git", "-C", self.scratch.name, "-c", "user.name=Fixture",
             "-c", "user.email=fixture@example.invalid", *args], text=True,
        ).strip()

    def commit(self, message):
        self.git("add", "-A")
        self.git("commit", "-qm", message)
        return self.git("rev-parse", "HEAD")

    def test_deleted_compose_still_requests_validation(self):
        (self.repo / "docker-compose.yml").unlink()
        candidate = self.commit("remove startup config")
        routes = checks_for_candidate(self.scratch.name, self.fork, candidate)
        self.assertTrue(routes.compose)

    def test_requirements_symlink_is_rejected(self):
        path = self.repo / "requirements.txt"
        path.unlink()
        os.symlink("elsewhere", path)
        candidate = self.commit("replace requirements")
        with self.assertRaises(ValueError):
            checks_for_candidate(self.scratch.name, self.fork, candidate)


if __name__ == "__main__":
    unittest.main()
