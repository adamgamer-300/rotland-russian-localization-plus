import base64
import hashlib
import json
from pathlib import Path
import struct
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import install
from tools import pck


def tiny_pack(path, content):
    blob = bytearray(112)
    records = []
    for name, data in content.items():
        blob += b'\0' * (-len(blob) % 16)
        records.append((name, len(blob)-112, data))
        blob += data
    blob += b'\0' * (-len(blob) % 16)
    directory = len(blob)
    blob += struct.pack('<I', len(records))
    for name, offset, data in records:
        raw = name.encode()+b'\0'
        raw += b'\0' * (-len(raw) % 4)
        blob += struct.pack('<I', len(raw))+raw+struct.pack('<QQ', offset, len(data))+hashlib.md5(data).digest()+struct.pack('<I', 0)
    blob[:40] = struct.pack('<6I2Q', 0x43504447, 3, 4, 6, 3, 2, 112, directory)
    path.write_bytes(blob)


class InstallerTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.release = self.root/'release'
        (self.release/'patches').mkdir(parents=True)
        self.game = self.root/'game'
        self.game.mkdir()
        self.base = {'content/mod_boot.gd': b'original boot\n', 'data/text.txt': 'Привет\n'.encode()}
        tiny_pack(self.game/'Rotland.pck', self.base)
        self.original = (self.game/'Rotland.pck').read_bytes()
        self.token = 'f'*64
        manifest = {'version': 'test', 'reference_alternative_sha256': self.token, 'profiles': {}}
        for profile, resources in [('alternative', {'data/text.txt': 'Новый перевод\n'.encode(), 'data/font.ttf': b'new font'}), ('selector', {'content/mod_boot.gd': ('const SHA = "'+self.token+'"\n').encode()})]:
            manifest['profiles'][profile] = []
            for i, (name, data) in enumerate(resources.items()):
                old = self.base.get(name, b'')
                payload = {'path': name, 'base_sha256': hashlib.sha256(old).hexdigest() if name in self.base else None, 'result_sha256': hashlib.sha256(data).hexdigest(), 'edits': [[0, len(old), base64.b64encode(data).decode()]]}
                filename = profile+str(i)+'.json'
                target = self.release/'patches'/filename
                target.write_text(json.dumps(payload), encoding='utf-8')
                manifest['profiles'][profile].append({'path': name, 'file': filename, 'sha256': install.sha(target)})
        (self.release/'manifest.json').write_text(json.dumps(manifest), encoding='utf-8')
        self.context = patch.object(install, 'HERE', self.release)
        self.context.start()
        self.addCleanup(self.context.stop)
        self.process = patch.object(install, 'running', return_value=False)
        self.process.start()
        self.addCleanup(self.process.stop)

    def test_roundtrip_and_added_assets(self):
        install.install(self.game)
        alt = self.game/install.ALT
        assets = install.read_assets(alt, ['data/font.ttf', 'data/text.txt'])
        self.assertEqual(assets['data/font.ttf'], b'new font')
        main = install.read_assets(self.game/'Rotland.pck', ['content/mod_boot.gd'])
        self.assertIn(install.sha(alt).encode(), main['content/mod_boot.gd'])
        install.install(self.game)  # Idempotent reinstall from own backup.
        install.install(self.game, restore=True)
        self.assertEqual((self.game/'Rotland.pck').read_bytes(), self.original)
        self.assertFalse(alt.exists())

    def test_verify_does_not_install(self):
        install.install(self.game, verify=True)
        self.assertEqual(sorted(p.name for p in self.game.iterdir()), ['Rotland.pck'])
        self.assertEqual((self.game/'Rotland.pck').read_bytes(), self.original)

    def test_unknown_resource_is_untouched(self):
        tiny_pack(self.game/'Rotland.pck', {**self.base, 'data/text.txt': b'upstream update'})
        before = (self.game/'Rotland.pck').read_bytes()
        with self.assertRaises(ValueError):
            install.install(self.game)
        self.assertEqual((self.game/'Rotland.pck').read_bytes(), before)

    def test_restore_cannot_downgrade_steam_update(self):
        install.install(self.game)
        (self.game/'Rotland.pck').write_bytes(b'new Steam build')
        with self.assertRaises(ValueError):
            install.install(self.game, restore=True)
        self.assertEqual((self.game/'Rotland.pck').read_bytes(), b'new Steam build')

    def test_platform_specific_assets_are_preserved(self):
        tiny_pack(self.game/'Rotland.pck', {**self.base, 'native/linux.cfg': b'linux-specific'})
        install.install(self.game)
        for name in ['Rotland.pck', install.ALT]:
            self.assertEqual(install.read_assets(self.game/name, ['native/linux.cfg'])['native/linux.cfg'], b'linux-specific')

    def test_foreign_alternative_is_not_overwritten(self):
        (self.game/install.ALT).write_bytes(b'other mod')
        with self.assertRaises(ValueError):
            install.install(self.game)
        self.assertEqual((self.game/install.ALT).read_bytes(), b'other mod')

    def test_rollback_on_partial_install(self):
        original_replace = install.os.replace
        calls = []
        def fail_second(src, dest):
            calls.append(dest)
            if len(calls) == 2:
                raise OSError('simulated permission error')
            return original_replace(src, dest)
        with patch.object(install.os, 'replace', side_effect=fail_second):
            with self.assertRaises(OSError):
                install.install(self.game)
        self.assertEqual((self.game/'Rotland.pck').read_bytes(), self.original)
        self.assertFalse((self.game/install.ALT).exists())

    def test_path_traversal_rejected(self):
        for name in ['../bad', '/bad', 'C:/bad', r'..\bad']:
            with self.assertRaises(ValueError):
                install.safe_path(name)


if __name__ == '__main__':
    unittest.main()
