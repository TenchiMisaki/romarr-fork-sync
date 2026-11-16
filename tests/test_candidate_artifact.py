"""Archive receipt validation and fail-closed extraction regression tests."""
import hashlib
import json
import tarfile
import tempfile
import unittest
from io import BytesIO
from pathlib import Path
from scripts.verify_candidate_artifact import verify

A="a"*40
B="b"*40
C="c"*40
D="d"*40

class ArtifactTests(unittest.TestCase):
    def make_fixture(self, root, bad_member=None):
        bundle=root/"source.tar"
        with tarfile.open(bundle, "w") as tar:
            for name,contents in (
                ("romarr/app.py",b"pass\n"),
                ("requirements.txt",b"requests\n"),
            ):
                payload=BytesIO(contents)
                info=tarfile.TarInfo(name)
                info.size=len(contents)
                tar.addfile(info,payload)
            if bad_member:
                info=tarfile.TarInfo(bad_member)
                info.size=1
                tar.addfile(info,BytesIO(b"x"))
        meta={
            "upstream_sha":A,"fork_sha":B,"candidate_sha":C,
            "candidate_tree_sha":D,"archive_sha256":hashlib.sha256(bundle.read_bytes()).hexdigest(),
            "remote_write":False,"promotion_authorized":False,
        }
        receipt=root/"receipt.json"
        receipt.write_text(json.dumps(meta),encoding="utf-8")
        return bundle,receipt

    def test_valid_source_extract(self):
        with tempfile.TemporaryDirectory() as tmp:
            base=Path(tmp)
            archive,receipt=self.make_fixture(base)
            out=verify(archive,receipt,base/"extract")
            self.assertEqual(out["candidate_tree_sha"],D)
            self.assertTrue((base/"extract"/"romarr"/"app.py").is_file())

    def test_digest_mismatch(self):
        with tempfile.TemporaryDirectory() as tmp:
            base=Path(tmp)
            archive,receipt=self.make_fixture(base)
            archive.write_bytes(archive.read_bytes()+b"x")
            with self.assertRaises(ValueError):
                verify(archive,receipt,base/"extract")

    def test_archive_traversal(self):
        with tempfile.TemporaryDirectory() as tmp:
            base=Path(tmp)
            archive,receipt=self.make_fixture(base,"../outside.txt")
            with self.assertRaises(ValueError):
                verify(archive,receipt,base/"extract")

    def test_duplicate_or_ambiguous_member_rejected(self):
        for duplicate_name in (
            "romarr/app.py", "./romarr/app.py", "romarr\\app.py"
        ):
            with self.subTest(member=duplicate_name):
                with tempfile.TemporaryDirectory() as tmp:
                    base=Path(tmp)
                    archive,receipt=self.make_fixture(base)
                    with tarfile.open(archive,"a") as tar:
                        payload=BytesIO(b"unexpected")
                        entry=tarfile.TarInfo(duplicate_name)
                        entry.size=len(payload.getvalue())
                        tar.addfile(entry,payload)
                    data=json.loads(receipt.read_text(encoding="utf-8"))
                    data["archive_sha256"]=hashlib.sha256(archive.read_bytes()).hexdigest()
                    receipt.write_text(json.dumps(data),encoding="utf-8")
                    with self.assertRaises(ValueError):
                        verify(archive,receipt,base/"extract")
                    self.assertFalse((base/"extract").exists())

    def test_case_insensitive_member_collision_rejected_before_extract(self):
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            archive, receipt = self.make_fixture(base, "romarr/App.py")
            data = json.loads(receipt.read_text(encoding="utf-8"))
            data["archive_sha256"] = hashlib.sha256(archive.read_bytes()).hexdigest()
            receipt.write_text(json.dumps(data), encoding="utf-8")
            with self.assertRaisesRegex(ValueError, "Duplicate or empty archive member path"):
                verify(archive, receipt, base / "extract")
            self.assertFalse((base / "extract").exists())

    def test_existing_target_not_overwritten(self):
        with tempfile.TemporaryDirectory() as tmp:
            base=Path(tmp)
            archive,receipt=self.make_fixture(base)
            (base/"extract").mkdir()
            with self.assertRaises(ValueError):
                verify(archive,receipt,base/"extract")

    def test_promotion_flag_forbidden(self):
        with tempfile.TemporaryDirectory() as tmp:
            base=Path(tmp)
            archive,receipt=self.make_fixture(base)
            data=json.loads(receipt.read_text())
            data["promotion_authorized"]=True
            receipt.write_text(json.dumps(data))
            with self.assertRaises(ValueError):
                verify(archive,receipt,base/"extract")

if __name__=="__main__":
    unittest.main()
