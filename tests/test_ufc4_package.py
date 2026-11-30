# SPDX-License-Identifier: GPL-2.0-or-later
"""Validate a built UFC4 Windows archive without executing the game."""
import hashlib
import json
from pathlib import Path
import sys
import zipfile


def sha256(data):
    return hashlib.sha256(data).hexdigest()


archive = Path(sys.argv[1]).resolve()
with zipfile.ZipFile(archive) as bundle:
    names = bundle.namelist()
    if len(names) != len(set(names)):
        raise AssertionError('duplicate archive members')
    if any(not name.startswith('UFC4NativePlus/') for name in names):
        raise AssertionError('archive must have one UFC4NativePlus root directory')
    required = {
        'UFC4NativePlus/UFC4.exe', 'UFC4NativePlus/UFC4Online.exe',
        'UFC4NativePlus/launcher.py', 'UFC4NativePlus/ufc4.ini',
        'UFC4NativePlus/bin/ufc4-runtime.exe',
        'UFC4NativePlus/bin/ufc4-runtime.link.json',
        'UFC4NativePlus/bin/SDL3.dll', 'UFC4NativePlus/bin/libc++.dll',
        'UFC4NativePlus/bin/libunwind.dll', 'UFC4NativePlus/bin/libwinpthread-1.dll',
        'UFC4NativePlus/python/python.exe', 'UFC4NativePlus/python/python313.dll',
        'UFC4NativePlus/python/python313.zip', 'UFC4NativePlus/scripts/game_check.py',
        'UFC4NativePlus/scripts/ufc4_profiles.json', 'UFC4NativePlus/tools/ufc4_server.py',
        'UFC4NativePlus/share/aerolib.inl', 'UFC4NativePlus/share/skip_movie.mkv',
        'UFC4NativePlus/LICENSE', 'UFC4NativePlus/THIRD_PARTY_NOTICES.md',
        'UFC4NativePlus/README-UFC4.md', 'UFC4NativePlus/MANIFEST.sha256',
        'UFC4NativePlus/BUILD-INFO.txt',
    }
    missing = required - set(names)
    if missing:
        raise AssertionError(f'missing archive files: {sorted(missing)}')
    for name in names:
        lower = name.lower()
        path = Path(name)
        if (path.name.lower() == 'eboot.bin' or lower.endswith(('.prx', '.sav', '.spv'))
                or path.name.lower().startswith('boot') and path.suffix.lower() == '.bin'
                or path.name in {'game_path.txt', 'launcher.json'}
                or {'cache', 'logs', 'user'} & set(path.parts)):
            raise AssertionError(f'forbidden game or user file: {name}')
    manifest = bundle.read('UFC4NativePlus/MANIFEST.sha256').decode('utf-8').splitlines()
    listed = {}
    for line in manifest:
        expected, relative = line.split('  ', 1)
        listed[relative] = expected
        actual = sha256(bundle.read('UFC4NativePlus/' + relative))
        if actual != expected:
            raise AssertionError(f'manifest mismatch: {relative}')
    expected_members = {'UFC4NativePlus/' + relative for relative in listed}
    expected_members.add('UFC4NativePlus/MANIFEST.sha256')
    if expected_members != set(names):
        raise AssertionError('manifest does not cover every archive member')
    link = json.loads(bundle.read('UFC4NativePlus/bin/ufc4-runtime.link.json'))
    if sha256(bundle.read('UFC4NativePlus/bin/ufc4-runtime.exe')) != link['output_sha256']:
        raise AssertionError('runtime hash differs from build manifest')
    pth = bundle.read('UFC4NativePlus/python/python313._pth').decode('utf-8')
    if '..\\scripts' not in pth or '..\\tools' not in pth:
        raise AssertionError('embedded Python cannot import packaged scripts/tools')

checksum = archive.with_suffix('.zip.sha256')
if checksum.is_file():
    expected = checksum.read_text(encoding='utf-8').split()[0]
    digest = hashlib.sha256()
    with archive.open('rb') as stream:
        for block in iter(lambda: stream.read(1024 * 1024), b''):
            digest.update(block)
    if digest.hexdigest() != expected:
        raise AssertionError('archive checksum sidecar mismatch')
print(f'PASS: {archive.name}: {len(names)} files, manifest and runtime hash verified')
