from pathlib import Path
import tempfile
import unittest

from scripts.validate_package_manifests import check_target


class ManifestTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.source = Path(temporary.name)
        self.target = self.source / "packaging" / "example"
        self.target.mkdir(parents=True)

    def test_yaml_json_xml_manifests_pass(self):
        (self.target / "docker-compose.yml").write_text("services:\n  romarr: {image: romarr}\n")
        (self.target / "manifest.json").write_text('{"name":"romarr"}\n')
        (self.target / "manifest.xml").write_text("<component><id>romarr</id></component>\n")
        self.assertEqual(check_target(self.source, "example"), 3)

    def test_compose_without_service_is_rejected(self):
        (self.target / "docker-compose.yml").write_text("services: {}\n")
        with self.assertRaisesRegex(ValueError, "docker-compose"):
            check_target(self.source, "example")

    def test_malformed_and_active_yaml_are_rejected(self):
        manifest = self.target / "manifest.yml"
        for contents in ("invalid: [", "!!python/object:builtins.object {}"):
            with self.subTest(contents=contents):
                manifest.write_text(contents)
                with self.assertRaisesRegex(ValueError, "manifest.yml"):
                    check_target(self.source, "example")

    def test_xml_doctype_is_rejected(self):
        (self.target / "manifest.xml").write_text("<!DOCTYPE romarr><romarr/>\n")
        with self.assertRaisesRegex(ValueError, "manifest.xml"):
            check_target(self.source, "example")

    def test_symlinks_are_rejected(self):
        (self.target / "manifest.yml").symlink_to(self.source / "outside.yml")
        with self.assertRaisesRegex(ValueError, "regular file"):
            check_target(self.source, "example")

    def test_no_recognized_manifest_cannot_pass(self):
        (self.target / "README.md").write_text("Documentation only.\n")
        with self.assertRaisesRegex(ValueError, "no supported manifests"):
            check_target(self.source, "example")

    def test_truenas_catalog_template_is_parsed_as_jinja(self):
        folder = self.source / "packaging/truenas/ix-dev/community/romarr/templates"
        folder.mkdir(parents=True)
        template = folder / "docker-compose.yaml"
        template.write_text("{% do renderer.add_container(values.image) %}\n{{ renderer.render() }}\n")
        self.assertEqual(check_target(self.source, "truenas"), 1)
        template.write_text("{% if value %}")
        with self.assertRaisesRegex(ValueError, "TemplateSyntaxError"):
            check_target(self.source, "truenas")


if __name__ == "__main__":
    unittest.main()
