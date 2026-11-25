"""Regression tests for the focused inventory update checker."""
import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
CHECKER = ROOT / 'scripts/check_inventory_update.py'
BASELINE = ROOT / 'inventories/phase1/focused-linux.json'


class InventoryUpdateTests(unittest.TestCase):
    def setUp(self):
        self.baseline = BASELINE.read_bytes()
        self.record = json.loads(self.baseline)

    def inventory(self, **changes):
        record = dict(self.record, **changes)
        return (json.dumps(record, sort_keys=True, separators=(',', ':')) + '\n').encode('ascii')

    def check_update(self, proposed, base=None):
        with tempfile.TemporaryDirectory() as directory:
            previous = Path(directory) / 'base.json'
            candidate = Path(directory) / 'proposed.json'
            previous.write_bytes(self.baseline if base is None else base)
            if proposed is not None:
                candidate.write_bytes(proposed)
            return subprocess.run(
                [sys.executable, '-I', '-B', str(CHECKER), str(previous), str(candidate)],
                capture_output=True, text=True, timeout=10,
            )

    def test_approved_inventory_can_advance(self):
        generation = self.record['generation']
        result = self.check_update(self.inventory(generation=generation + 1))
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn(f'{generation} -> {generation + 1}', result.stdout)

    def test_rejects_invalid_transitions(self):
        generation = self.record['generation']
        cases = (
            ('rollback', self.inventory(generation=generation + 1), self.baseline),
            ('repeat', self.baseline, self.baseline),
            ('jump', self.baseline, self.inventory(generation=generation + 2)),
        )
        for label, base, proposed in cases:
            with self.subTest(label=label):
                result = self.check_update(proposed, base)
                self.assertEqual(result.returncode, 1)
                self.assertIn('exactly one higher', result.stderr)

    def test_rejects_invalid_inventory(self):
        generation = self.record['generation'] + 1
        cases = (
            ('missing file', None, 'could not read inventory'),
            ('oversized', b'x' * 16385, 'invalid inventory size'),
            ('invalid fields', b'{}\n', 'invalid inventory fields'),
            ('noncanonical', b' ' + self.inventory(generation=generation), 'canonical JSON'),
            ('boolean generation', self.inventory(generation=True), 'invalid generation'),
            ('bad source commit', self.inventory(generation=generation, source_sha='wrong'), 'invalid source commit'),
            ('duplicate IDs', self.inventory(generation=generation, case_ids=['one', 'one']), 'invalid test IDs'),
            ('changed IDs', self.inventory(generation=generation, case_ids=['different']), 'checksum mismatch'),
        )
        for label, proposed, reason in cases:
            with self.subTest(label=label):
                result = self.check_update(proposed)
                self.assertEqual(result.returncode, 1)
                self.assertIn(reason, result.stderr)


if __name__ == '__main__':
    unittest.main()
