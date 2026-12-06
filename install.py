#!/usr/bin/env python3
"""Alternative Russian translation installer for Rotland. Python 3.10+, standard library only."""
import argparse
import base64
import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import struct
import sys
import tempfile
from tools import pck

HERE = Path(__file__).resolve().parent
STATE = '.rotland-altplus.json'
ALT = 'Rotland.alternative.pck'


def sha(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def safe_path(name):
    if '\\' in name or ':' in name or name.startswith('/') or '..' in Path(name).parts:
        raise ValueError('Unsafe resource path: ' + name)
    return name


def delta(original, patch):
    expected = patch['base_sha256']
    actual = hashlib.sha256(original).hexdigest()
    if expected is not None and actual != expected:
        raise ValueError('Несовместимая версия ресурса: ' + patch['path'])
    if expected is None and original:
        raise ValueError('Ресурс уже существует: ' + patch['path'])
    result = bytearray()
    at = 0
    for start, end, encoded in patch['edits']:
        if not (at <= start <= end <= len(original)):
            raise ValueError('Invalid patch span')
        result += original[at:start]
        result += base64.b64decode(encoded, validate=True)
        at = end
    result += original[at:]
    if hashlib.sha256(result).hexdigest() != patch['result_sha256']:
        raise ValueError('Повреждён патч: ' + patch['path'])
    return bytes(result)


def steam_games():
    roots = [Path.home()/'.local/share/Steam', Path.home()/'.steam/steam',
             Path.home()/'.var/app/com.valvesoftware.Steam/.local/share/Steam']
    if os.name == 'nt':
        import winreg
        try:
            with winreg.OpenKey(winreg.HKEY_CURRENT_USER, r'Software\Valve\Steam') as key:
                roots.insert(0, Path(winreg.QueryValueEx(key, 'SteamPath')[0]))
        except OSError:
            pass
        roots += [Path(os.environ.get('ProgramFiles(x86)', 'C:/Program Files (x86)'))/'Steam']
    libraries = set(roots)
    for root in roots:
        vdf = root/'steamapps/libraryfolders.vdf'
        if vdf.exists():
            for path in re.findall(r'"path"\s*"([^"]+)"', vdf.read_text(encoding='utf-8')):
                libraries.add(Path(path.replace('\\\\', '\\')))
    found = []
    for root in libraries:
        manifest = root/'steamapps/appmanifest_5534180.acf'
        if manifest.exists():
            match = re.search(r'"installdir"\s*"([^"]+)"', manifest.read_text(encoding='utf-8'))
            if match:
                game = root/'steamapps/common'/match[1]
                if (game/'Rotland.pck').is_file():
                    found.append(game.resolve())
    return sorted(set(found))


def running():
    if os.name == 'nt':
        result = subprocess.run(['tasklist', '/FO', 'CSV', '/NH'], capture_output=True, text=True)
        if result.returncode:
            raise RuntimeError('Не удалось проверить запущенные программы. Закройте игру и проверьте доступность tasklist.')
        return any('rotland' in line.lower() for line in result.stdout.splitlines())
    proc = Path('/proc')
    if proc.exists():
        for path in proc.glob('[0-9]*/comm'):
            try:
                if 'rotland' in path.read_text().lower():
                    return True
            except (OSError, UnicodeError):
                pass
    return False


def read_assets(path, wanted):
    _, entries = pck.unpack_index(path)
    records = {e['name']: e for e in entries}
    out = {}
    with path.open('rb') as stream:
        for name in wanted:
            if name in records:
                entry = records[name]
                stream.seek(entry['offset'])
                blob = stream.read(entry['size'])
                if hashlib.md5(blob).digest() != entry['digest']:
                    raise ValueError('Повреждён ресурс: ' + name)
                out[name] = blob
    return out


def patched_resources(original, records, target):
    wanted = [safe_path(r['path']) for r in records]
    assets = read_assets(original, wanted)
    for record in records:
        payload = HERE/'patches'/safe_path(record['file'])
        if sha(payload) != record['sha256']:
            raise ValueError('Повреждён файл патча: ' + payload.name)
        patch = json.loads(payload.read_text(encoding='utf-8'))
        if patch['path'] != record['path']:
            raise ValueError('Patch path mismatch')
        dest = target/record['path']
        dest.parent.mkdir(parents=True, exist_ok=True)
        dest.write_bytes(delta(assets.get(record['path'], b''), patch))


def install(game, restore=False, verify=False):
    game = Path(game).resolve()
    target = game/'Rotland.pck'
    if not target.is_file():
        raise ValueError('Не найден Rotland.pck в ' + str(game))
    if not verify and running():
        raise RuntimeError('Сначала закройте Rotland.')
    state_path = game/STATE
    state = json.loads(state_path.read_text(encoding='utf-8')) if state_path.exists() else {}
    current = sha(target)
    alt = game/ALT
    if restore:
        if not state:
            raise ValueError('Не найдена запись установки перевода. Ничего не изменено.')
        if current not in [state['selector_sha256'], state['original_sha256']]:
            raise ValueError('Steam обновил игру или пакет изменён. Старый оригинал не восстановлен поверх новой версии.')
        if alt.exists() and sha(alt) != state['alternative_sha256']:
            raise ValueError('Альтернативный пакет изменён другим модом. Ничего не удалено.')
        backup = game/safe_path(state['backup'])
        if not backup.is_file() or sha(backup) != state['original_sha256']:
            raise ValueError('Резервная копия отсутствует или повреждена.')
        if verify:
            return 'Резервная копия и установленные файлы проверены.'
        stage = game/'Rotland.pck.altplus-restore'
        if stage.exists():
            raise ValueError('Остался временный файл предыдущего восстановления: ' + str(stage))
        shutil.copy2(backup, stage)
        os.replace(stage, target)
        alt.unlink(missing_ok=True)
        state_path.unlink()
        return 'Оригинал восстановлен. В настройках выберите штатный русский язык.'
    if state and current == state.get('selector_sha256'):
        original = game/safe_path(state['backup'])
        if not original.is_file() or sha(original) != state['original_sha256']:
            raise ValueError('Резервная копия отсутствует или повреждена.')
    else:
        original = target
    existing_alt = sha(alt) if alt.exists() else None
    manifest = json.loads((HERE/'manifest.json').read_text(encoding='utf-8'))
    with tempfile.TemporaryDirectory(prefix='.altplus-', dir=game) as folder:
        stage = Path(folder)
        for profile in ['alternative', 'selector']:
            patched_resources(original, manifest['profiles'][profile], stage/profile)
        alternative = stage/ALT
        pck.build(original, stage/'alternative', alternative)
        # Steam verifies its own files but leaves our extra pack behind.
        # Accept an exact reconstruction or a known earlier release without
        # requiring an installer record created by a different installation path.
        recognized = {sha(alternative), manifest['reference_alternative_sha256']}
        recognized.update(manifest.get('previous_alternative_sha256', []))
        if state.get('alternative_sha256'):
            recognized.add(state['alternative_sha256'])
        if existing_alt is not None and existing_alt not in recognized:
            raise ValueError('Найден неизвестный альтернативный пакет. Ничего не заменено. '
                             'Сохраните его копию и удалите пакет средствами установившего его мода.')
        # Linux exports may differ in platform assets; bind selector to this locally built pack.
        boot = stage/'selector/content/mod_boot.gd'
        text = boot.read_text(encoding='utf-8')
        expected = manifest['reference_alternative_sha256']
        if text.count(expected) != 1:
            raise ValueError('Не удалось связать два языковых профиля.')
        boot.write_bytes(text.replace(expected, sha(alternative)).encode('utf-8'))
        selector = stage/'Rotland.pck'
        pck.build(original, stage/'selector', selector)
        if verify:
            return 'Совместимость ресурсов и сборка обоих профилей проверены. Установка не выполнялась.'
        if sha(target) != current:
            raise ValueError('Steam изменил игру во время сборки. Установка отменена.')
        if (sha(alt) if alt.exists() else None) != existing_alt:
            raise ValueError('Альтернативный пакет изменился во время сборки. Установка отменена.')
        original_hash = sha(original)
        backup = game/'.rotland-altplus-backup'/original_hash/'Rotland.pck'
        backup.parent.mkdir(parents=True, exist_ok=True)
        if not backup.exists():
            shutil.copy2(original, backup)
        if sha(backup) != original_hash:
            raise ValueError('Ошибка проверки резервной копии.')
        if existing_alt is not None and existing_alt != sha(alternative):
            prior = backup.parent/'alternatives'/existing_alt/ALT
            prior.parent.mkdir(parents=True, exist_ok=True)
            if not prior.exists():
                shutil.copy2(alt, prior)
            if sha(prior) != existing_alt:
                raise ValueError('Ошибка проверки копии предыдущего перевода.')
        new_state = dict(version=manifest['version'], original_sha256=original_hash,
                         selector_sha256=sha(selector), alternative_sha256=sha(alternative),
                         backup=backup.relative_to(game).as_posix())
        # Originals for rollback live in this same-filesystem staging directory.
        shutil.copy2(target, stage/'rollback.pck')
        if alt.exists():
            shutil.copy2(alt, stage/'rollback-alt.pck')
        try:
            shutil.copymode(target, selector)
            os.replace(alternative, alt)
            os.replace(selector, target)
            record = stage/'state.json'
            record.write_text(json.dumps(new_state, indent=2)+'\n', encoding='utf-8')
            os.replace(record, state_path)
        except OSError:
            shutil.copy2(stage/'rollback.pck', target)
            if (stage/'rollback-alt.pck').exists():
                shutil.copy2(stage/'rollback-alt.pck', alt)
            else:
                alt.unlink(missing_ok=True)
            raise
    return 'Перевод установлен. Запустите игру и выберите «Русский — альтернативный»; подтвердите перезапуск.'


def main():
    parser = argparse.ArgumentParser(description='Русский перевод Rotland — установка и удаление перевода')
    parser.add_argument('--game-dir', type=Path, help='Папка с Rotland.pck')
    parser.add_argument('--restore', action='store_true', help='Восстановить оригинал')
    parser.add_argument('--verify', action='store_true', help='Собрать и проверить без замены файлов')
    args = parser.parse_args()
    try:
        game = args.game_dir
        if game is None:
            games = steam_games()
            if len(games) != 1:
                raise ValueError('Укажите --game-dir "путь к папке игры". Найдено установок: '+str(len(games)))
            game = games[0]
        print(install(game, args.restore, args.verify))
        return 0
    except (OSError, ValueError, RuntimeError, KeyError, struct.error) as error:
        print('Ошибка: '+str(error), file=sys.stderr)
        return 1


if __name__ == '__main__':
    sys.exit(main())
