import json
from pathlib import Path
import sys
import unittest
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import install

class ReleaseTests(unittest.TestCase):
    def test_shipped_payload_integrity(self):
        root = Path(__file__).resolve().parents[1]
        manifest = json.loads((root/'manifest.json').read_text(encoding='utf-8'))
        for records in manifest['profiles'].values():
            for record in records:
                payload = root/'patches'/install.safe_path(record['file'])
                self.assertEqual(install.sha(payload), record['sha256'])
                patch = json.loads(payload.read_text(encoding='utf-8'))
                self.assertEqual(patch['path'], record['path'])
                install.safe_path(patch['path'])
                self.assertEqual(len(patch['result_sha256']), 64)
