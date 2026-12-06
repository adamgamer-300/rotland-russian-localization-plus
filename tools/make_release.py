#!/usr/bin/env python3
"""Export byte-range patches from three local PCK files; no game package is copied."""
import argparse
import base64
import difflib
import hashlib
import json
from pathlib import Path
import sys
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from tools import pck


def assets(path):
    _, entries = pck.unpack_index(path)
    out = {}
    with path.open('rb') as stream:
        for entry in entries:
            stream.seek(entry['offset'])
            blob = stream.read(entry['size'])
            if hashlib.md5(blob).digest() != entry['digest']:
                raise ValueError('Corrupt asset: '+entry['name'])
            out[entry['name']] = blob
    return out


def export(original, selector, alternative, output, version, game_version, build):
    base = assets(original)
    output.mkdir(parents=True, exist_ok=True)
    previous_manifest = output/'manifest.json'
    previous = json.loads(previous_manifest.read_text(encoding='utf-8')) if previous_manifest.exists() else {}
    folder = output/'patches'
    folder.mkdir(exist_ok=True)
    manifest = dict(name='Русский перевод Rotland', version=version, game_version=game_version,
                    steam_app_id=5534180, steam_build_id=build,
                    reference_original_sha256=hashlib.sha256(original.read_bytes()).hexdigest(),
                    reference_alternative_sha256=hashlib.sha256(alternative.read_bytes()).hexdigest(), profiles={})
    recognized = set(previous.get('previous_alternative_sha256', []))
    if previous.get('reference_alternative_sha256'):
        recognized.add(previous['reference_alternative_sha256'])
    recognized.discard(manifest['reference_alternative_sha256'])
    manifest['previous_alternative_sha256'] = sorted(recognized)
    for profile, file in [('alternative', alternative), ('selector', selector)]:
        records = []
        for name, new in assets(file).items():
            old = base.get(name, b'')
            if old == new:
                continue
            a, b = old.splitlines(keepends=True), new.splitlines(keepends=True)
            offsets = [0]
            for line in a:
                offsets.append(offsets[-1]+len(line))
            edits = [[offsets[i], offsets[j], base64.b64encode(b''.join(b[k:l])).decode()]
                     for op, i, j, k, l in difflib.SequenceMatcher(None, a, b).get_opcodes() if op != 'equal']
            key = hashlib.sha256((profile+'/'+name).encode()).hexdigest()[:20]+'.json'
            patch = dict(path=name, base_sha256=hashlib.sha256(old).hexdigest() if name in base else None,
                         result_sha256=hashlib.sha256(new).hexdigest(), edits=edits)
            encoded = (json.dumps(patch, separators=(',', ':'), ensure_ascii=False)+'\n').encode()
            (folder/key).write_bytes(encoded)
            records.append(dict(path=name, file=key, sha256=hashlib.sha256(encoded).hexdigest()))
        manifest['profiles'][profile] = records
    (output/'manifest.json').write_text(json.dumps(manifest, ensure_ascii=False, indent=2)+'\n', encoding='utf-8')


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    for arg in ['original', 'selector', 'alternative', 'output']:
        parser.add_argument('--'+arg, required=True, type=Path)
    parser.add_argument('--version', required=True)
    parser.add_argument('--game-version', required=True)
    parser.add_argument('--build', required=True, type=int)
    args = parser.parse_args()
    export(args.original, args.selector, args.alternative, args.output, args.version, args.game_version, args.build)
