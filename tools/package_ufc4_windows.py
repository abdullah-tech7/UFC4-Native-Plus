# SPDX-License-Identifier: GPL-2.0-or-later
"""Create a deterministic UFC4 Native Plus Windows archive from verified build inputs."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
import tempfile
import zipfile

SOURCE = Path(__file__).resolve().parent.parent
PACKAGE = 'UFC4NativePlus'
FIXED_TIME = (2026, 1, 1, 0, 0, 0)
SYSTEM_DLLS = {
    'kernel32.dll', 'user32.dll', 'gdi32.dll', 'shell32.dll', 'ole32.dll',
    'oleaut32.dll', 'comdlg32.dll', 'shlwapi.dll', 'ws2_32.dll', 'bcrypt.dll',
    'ntdll.dll', 'winmm.dll', 'imm32.dll', 'version.dll', 'setupapi.dll',
    'cfgmgr32.dll', 'dwmapi.dll', 'uxtheme.dll', 'crypt32.dll', 'msvcrt.dll',
    'vulkan-1.dll', 'dbghelp.dll', 'synchronization.dll', 'onecore.dll',
    'comctl32.dll', 'advapi32.dll', 'hid.dll', 'xinput1_1.dll', 'xinput1_2.dll',
    'xinput1_3.dll', 'xinput1_4.dll', 'dinput8.dll', 'd3d11.dll', 'd3d12.dll',
    'dxgi.dll', 'opengl32.dll', 'wininet.dll', 'urlmon.dll', 'iphlpapi.dll',
    'dxcore.dll', 'avrt.dll', 'mmdevapi.dll',
}
RUNTIME_TOOLS = (
    'ufc4_launcher.py', 'ufc4_online.py', 'ufc4_server.py', 'ufc3_server.py',
    'ufc3_auth.py', 'ufc3_games.py', 'blaze_tdf.py', 'gen_import_names.py',
)


def sha256(path):
    digest = hashlib.sha256()
    with Path(path).open('rb') as stream:
        for block in iter(lambda: stream.read(1024 * 1024), b''):
            digest.update(block)
    return digest.hexdigest()


def lock_entry(name):
    for line in (SOURCE / 'packaging/windows/deps.lock').read_text(encoding='utf-8').splitlines():
        fields = line.split()
        if len(fields) >= 4 and fields[0] == name and fields[1] == 'archive':
            return fields[2], fields[3]
    raise ValueError(f'Missing pinned archive in deps.lock: {name}')


def run(command, **kwargs):
    return subprocess.run(command, check=True, text=True, errors='replace', **kwargs)


def git_value(*arguments):
    try:
        return run(['git', *arguments], cwd=SOURCE, stdout=subprocess.PIPE).stdout.strip()
    except (OSError, subprocess.CalledProcessError):
        return 'unknown'


def extract_python(archive, destination):
    _, expected = lock_entry('python-embed')
    if sha256(archive) != expected.removeprefix('sha256:'):
        raise ValueError('Python embeddable archive does not match packaging/windows/deps.lock')
    with zipfile.ZipFile(archive) as bundle:
        for member in bundle.infolist():
            path = Path(member.filename)
            if path.is_absolute() or '..' in path.parts:
                raise ValueError(f'Unsafe Python archive member: {member.filename}')
        bundle.extractall(destination)
    paths = list(destination.glob('python*._pth'))
    if len(paths) != 1:
        raise ValueError('Python embeddable archive must contain one python*._pth')
    version = re.search(r'python(\d+)\._pth', paths[0].name).group(1)
    paths[0].write_text(f'python{version}.zip\n.\n..\\scripts\n..\\tools\n', encoding='utf-8')


def imports(path, readobj):
    output = run([str(readobj), '--coff-imports', str(path)], stdout=subprocess.PIPE).stdout
    return re.findall(r'^\s*Name: (.+?)\s*$', output, re.MULTILINE)


def is_system_dll(name):
    lower = name.lower()
    return lower in SYSTEM_DLLS or lower.startswith(('api-ms-win-', 'ext-ms-win-'))


def find_dll(name, directories):
    for directory in directories:
        candidate = directory / name
        if candidate.is_file():
            return candidate
    wanted = name.lower()
    for directory in directories:
        if directory.is_dir():
            for candidate in directory.iterdir():
                if candidate.is_file() and candidate.name.lower() == wanted:
                    return candidate
    raise ValueError(f'Required runtime DLL is missing: {name}')


def require_amd64(path, readobj):
    output = run([str(readobj), '--file-headers', str(path)], stdout=subprocess.PIPE).stdout
    if 'IMAGE_FILE_MACHINE_AMD64' not in output:
        raise ValueError(f'Not an AMD64 PE file: {path}')


def copy_dll_closure(stage, dll_dir, readobj):
    binaries = [stage / 'UFC4.exe', stage / 'UFC4Online.exe', stage / 'bin/ufc4-runtime.exe']
    search = [dll_dir, stage / 'bin']
    copied = {}
    pending = list(binaries)
    while pending:
        binary = pending.pop()
        require_amd64(binary, readobj)
        for name in imports(binary, readobj):
            lower = name.lower()
            if is_system_dll(name) or lower in copied:
                continue
            found = find_dll(name, search)
            require_amd64(found, readobj)
            target = stage / 'bin' / name
            shutil.copy2(found, target)
            copied[lower] = target
            pending.append(target)
    return copied


def copy_licenses(stage, directory):
    destination = stage / 'licenses'
    destination.mkdir()
    for path in sorted(directory.iterdir()):
        if path.is_file() and path.name != 'THIRD-PARTY.md':
            shutil.copy2(path, destination / path.name)
    supplements = {
        SOURCE / 'gpu/third_party/fonts/LICENSE-DejaVu.txt': 'DejaVu-LICENSE.txt',
        SOURCE / 'third_party/minimp3/LICENSE': 'minimp3-LICENSE.txt',
        SOURCE / 'gpu/shadps4/LICENSE': 'shadPS4-LICENSE.txt',
    }
    for source, name in supplements.items():
        if source.is_file():
            shutil.copy2(source, destination / name)


def validate_stage(stage):
    required = (
        'UFC4.exe', 'UFC4Online.exe', 'launcher.py', 'ufc4.ini', 'VERSION',
        'bin/ufc4-runtime.exe', 'bin/ufc4-runtime.link.json', 'bin/SDL3.dll',
        'bin/libc++.dll', 'bin/libunwind.dll', 'bin/libwinpthread-1.dll',
        'python/python.exe', 'python/python313.dll', 'python/python313.zip',
        'scripts/game_check.py', 'scripts/ufc4_profiles.json', 'tools/ufc4_server.py',
        'share/aerolib.inl', 'share/skip_movie.mkv', 'LICENSE',
        'THIRD_PARTY_NOTICES.md', 'README-UFC4.md',
    )
    for relative in required:
        if not (stage / relative).is_file():
            raise ValueError(f'Package is missing required file: {relative}')
    for path in stage.rglob('*'):
        relative = path.relative_to(stage)
        lower = relative.as_posix().lower()
        if path.is_dir() and relative.parts[0] in {'cache', 'logs', 'user'}:
            raise ValueError(f'Forbidden runtime directory in package: {relative}')
        if path.is_file():
            if (lower == 'eboot.bin' or lower.endswith(('.prx', '.sav', '.spv'))
                    or path.name.lower().startswith('boot') and path.suffix == '.bin'
                    or relative.parts[0] in {'cache', 'logs', 'user'}
                    or path.name in {'game_path.txt', 'launcher.json'}):
                raise ValueError(f'Forbidden game or user file in package: {relative}')
    measured = json.loads((stage / 'bin/ufc4-runtime.link.json').read_text(encoding='utf-8'))
    if sha256(stage / 'bin/ufc4-runtime.exe') != measured['output_sha256']:
        raise ValueError('Packaged runtime does not match its build manifest')
    source_bytes = str(SOURCE).encode('utf-8')
    for path in stage.rglob('*'):
        if path.suffix.lower() in {'.exe', '.dll', '.pyd'} and source_bytes in path.read_bytes():
            raise ValueError(f'Build-host path embedded in PE file: {path.relative_to(stage)}')


def write_manifest(stage):
    lines = []
    for path in sorted(stage.rglob('*')):
        if path.is_file() and path.name != 'MANIFEST.sha256':
            lines.append(f'{sha256(path)}  {path.relative_to(stage).as_posix()}')
    (stage / 'MANIFEST.sha256').write_text('\n'.join(lines) + '\n', encoding='utf-8')


def write_archive(stage, archive):
    archive.parent.mkdir(parents=True, exist_ok=True)
    temporary = archive.with_suffix('.tmp')
    with zipfile.ZipFile(temporary, 'w', zipfile.ZIP_DEFLATED, compresslevel=9) as bundle:
        for base, directories, files in os.walk(stage):
            directories.sort()
            for name in sorted(files):
                path = Path(base) / name
                info = zipfile.ZipInfo((Path(PACKAGE) / path.relative_to(stage)).as_posix(), FIXED_TIME)
                info.compress_type = zipfile.ZIP_DEFLATED
                info.external_attr = (0o755 if path.suffix.lower() in {'.exe', '.dll', '.pyd'} else 0o644) << 16
                bundle.writestr(info, path.read_bytes(), compress_type=zipfile.ZIP_DEFLATED, compresslevel=9)
    temporary.replace(archive)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--build', type=Path, required=True)
    parser.add_argument('--compiler', type=Path, required=True)
    parser.add_argument('--python-zip', type=Path, required=True)
    parser.add_argument('--share', type=Path, required=True)
    parser.add_argument('--dll-dir', type=Path, required=True)
    parser.add_argument('--licenses', type=Path, required=True)
    parser.add_argument('--dist', type=Path, default=SOURCE / 'dist')
    parser.add_argument('--version', default='ufc4-nativeplus-1.3.0')
    args = parser.parse_args()
    build = args.build.resolve()
    readobj = args.compiler.resolve().with_name('llvm-readobj.exe')
    if not readobj.is_file():
        raise ValueError(f'llvm-readobj is missing beside the compiler: {readobj}')
    for relative in ('UFC4.exe', 'UFC4Online.exe', 'bin/ufc4-runtime.exe',
                     'bin/ufc4-runtime.link.json'):
        if not (build / relative).is_file():
            raise ValueError(f'Build output is missing: {build / relative}')
    _, aerolib_expected = lock_entry('aerolib.inl')
    if sha256(args.share / 'aerolib.inl') != aerolib_expected.removeprefix('sha256:'):
        raise ValueError('share/aerolib.inl does not match packaging/windows/deps.lock')

    with tempfile.TemporaryDirectory(prefix='ufc4-package-') as directory:
        stage = Path(directory) / PACKAGE
        (stage / 'bin').mkdir(parents=True)
        (stage / 'scripts').mkdir()
        (stage / 'tools').mkdir()
        (stage / 'share').mkdir()
        shutil.copy2(build / 'UFC4.exe', stage / 'UFC4.exe')
        shutil.copy2(build / 'UFC4Online.exe', stage / 'UFC4Online.exe')
        shutil.copy2(build / 'bin/ufc4-runtime.exe', stage / 'bin/ufc4-runtime.exe')
        shutil.copy2(build / 'bin/ufc4-runtime.link.json', stage / 'bin/ufc4-runtime.link.json')
        shutil.copy2(SOURCE / 'tools/ufc4_launcher.py', stage / 'launcher.py')
        for path in sorted((SOURCE / 'scripts').glob('*.py')):
            shutil.copy2(path, stage / 'scripts' / path.name)
        shutil.copy2(SOURCE / 'scripts/ufc4_profiles.json', stage / 'scripts/ufc4_profiles.json')
        for name in RUNTIME_TOOLS:
            shutil.copy2(SOURCE / 'tools' / name, stage / 'tools' / name)
        shutil.copy2(args.share / 'aerolib.inl', stage / 'share/aerolib.inl')
        shutil.copy2(args.share / 'skip_movie.mkv', stage / 'share/skip_movie.mkv')
        shutil.copy2(SOURCE / 'packaging/windows/ufc4.ini', stage / 'ufc4.ini')
        shutil.copy2(SOURCE / 'packaging/windows/README-UFC4.md', stage / 'README-UFC4.md')
        shutil.copy2(SOURCE / 'LICENSE', stage / 'LICENSE')
        shutil.copy2(SOURCE / 'THIRD_PARTY_NOTICES.md', stage / 'THIRD_PARTY_NOTICES.md')
        shutil.copy2(SOURCE / 'packaging/windows/deps.lock', stage / 'deps.lock')
        (stage / 'VERSION').write_text(args.version + '\n', encoding='utf-8')
        extract_python(args.python_zip.resolve(), stage / 'python')
        copy_licenses(stage, args.licenses.resolve())
        dlls = copy_dll_closure(stage, args.dll_dir.resolve(), readobj)
        validate_stage(stage)
        build_info = {
            'version': args.version,
            'source_commit': git_value('rev-parse', 'HEAD'),
            'source_dirty': git_value('status', '--porcelain') != '',
            'runtime_sha256': sha256(stage / 'bin/ufc4-runtime.exe'),
            'python_embed_sha256': sha256(args.python_zip),
            'deps_lock_sha256': sha256(SOURCE / 'packaging/windows/deps.lock'),
            'dlls': sorted(dlls),
        }
        (stage / 'BUILD-INFO.txt').write_text(json.dumps(build_info, indent=2) + '\n', encoding='utf-8')
        write_manifest(stage)
        archive = args.dist.resolve() / 'UFC4NativePlus-windows-x86_64.zip'
        write_archive(stage, archive)
        archive_hash = sha256(archive)
        (archive.with_suffix('.zip.sha256')).write_text(
            f'{archive_hash}  {archive.name}\n', encoding='utf-8')
        (archive.with_suffix('.zip.build.txt')).write_text(
            (stage / 'BUILD-INFO.txt').read_text(encoding='utf-8')
            + f'archive_sha256: {archive_hash}\n', encoding='utf-8')
        print(archive)
        print(archive_hash)


if __name__ == '__main__':
    main()
