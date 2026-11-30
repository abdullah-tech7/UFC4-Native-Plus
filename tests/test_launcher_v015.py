# SPDX-License-Identifier: GPL-2.0-or-later
"""Exercise the installed launcher with a fake child; never runs a game/GPU."""
from pathlib import Path
import contextlib
import importlib.util
import io
import os
import shutil
import sys
import tempfile
from types import SimpleNamespace
import zipfile

sys.dont_write_bytecode = True
source_package = Path(sys.argv[1]).resolve()
workspace = tempfile.TemporaryDirectory(prefix='ufc4-launcher-smoke-')
if source_package.is_file():
    with zipfile.ZipFile(source_package) as bundle:
        bundle.extractall(workspace.name)
    source_package = Path(workspace.name) / 'UFC4NativePlus'
package = Path(workspace.name) / 'smoke-package'
shutil.copytree(source_package, package)
spec = importlib.util.spec_from_file_location('ufc4_packaged_launcher', package / 'launcher.py')
launcher = importlib.util.module_from_spec(spec)
spec.loader.exec_module(launcher)
cache = package / 'cache/smoke'
cache.mkdir(parents=True)
(cache / 'ready.json').write_text('{}', encoding='utf-8')
(cache / 'link.json').write_text('{"fs_loads_patched": []}', encoding='utf-8')
launcher.prepare_game = lambda game: (cache, {'title': 'CUSA14209', 'version': '28.00'})
captured = []
backups = []
launcher.launch_guard = lambda user: contextlib.nullcontext()
launcher.create_backup = lambda source, destination: backups.append((source, destination))
launcher.online_guest_patch = lambda boot: package / 'online-empty-map.bin'


def arguments(**changes):
    values = dict(game=package / 'game', prepare_only=False, timeout=0, settings=package / 'launcher.json',
                  addons='', online_mode='offline', online_server='', check_host=False)
    values.update(changes)
    return SimpleNamespace(**values)


class FakeChild:
    def __init__(self, command, *, cwd, env, stdout, stderr, **kwargs):
        captured.append((command, cwd, env))
        self.stdout = io.BytesIO()

    def wait(self, timeout):
        assert timeout is None
        return 0


original = launcher.subprocess.Popen
os.environ['BB_ONLINE_SERVER'] = 'must-not-be-used.invalid'
os.environ['BB_ALPHA_TO_MASK'] = '0'
os.environ['SHADPS4_BC_MODE'] = '0'
launcher.subprocess.Popen = FakeChild
try:
    with contextlib.redirect_stdout(io.StringIO()):
        assert launcher.launch(arguments()) == 0
finally:
    launcher.subprocess.Popen = original
assert len(captured) == 1
assert backups == [(package / 'user/savedata', package / 'user/save_backups')]
command, cwd, env = captured[0]
assert Path(command[0]) == package / 'bin/ufc4-runtime.exe' and cwd == package
assert command[-2:] == ['--timeout', '0']
assert 'BB_ONLINE_SERVER' not in env
for key, value in {
    'BB_ALPHA_TO_MASK': '1', 'SHADPS4_BC_MODE': '3', 'BB_FPS_LIMIT': '90',
    'BB_LANGUAGE': '8', 'BB_INTERNAL_WIDTH': '2560', 'BB_INTERNAL_HEIGHT': '1440',
    'BB_FULLSCREEN': '1', 'BB_READBACKS': '2', 'BB_READBACK_LINEAR': '1',
    'BB_GPU_WRITE_TWINS': '0', 'BB_PREUPLOAD': '1', 'BB_WRITE_WINDOW': '0',
    'BB_WRITE_STEP': '0', 'BB_NEO': '1', 'BB_PATCH_SHADERS': '0',
    'BB_HEAP_HOOKS': '0', 'BB_HONEST_LABELS': '1', 'BB_PRESENT_MODE': 'Fifo',
    'BB_FRAMES_AHEAD': '2', 'BB_PREP_WORKERS': '6', 'BB_CROWD_CULL': '1',
    'BB_ANISO': '16',
}.items():
    assert env[key] == value, (key, env.get(key))
assert env['BB_USER_DIR'] == env['BB_GPU_USER_DIR'] == str(package / 'user')
assert env['BB_UPSCALER'] == 'off'
assert 'BB_UFC4_TEXTURE_PROBE_DIR' not in env

captured.clear()
backups.clear()
with contextlib.redirect_stdout(io.StringIO()):
    assert launcher.launch(arguments(prepare_only=True)) == 0
assert not captured and not backups

launcher.subprocess.Popen = FakeChild
try:
    with contextlib.redirect_stdout(io.StringIO()):
        assert launcher.launch(arguments(online_mode='join', online_server='127.0.0.1')) == 0
finally:
    launcher.subprocess.Popen = original
assert len(captured) == 1 and captured[0][2]['BB_ONLINE_SERVER'] == '127.0.0.1'

captured.clear()
backups.clear()
server_roots = []
server_starts = []
server_stops = []


class FakeServer:
    def __init__(self, root, address, log_dir):
        server_roots.append((root, address, log_dir))

    def start(self):
        server_starts.append(True)

    def stop(self):
        server_stops.append(True)


launcher.PrivateServer = FakeServer
launcher.subprocess.Popen = FakeChild
try:
    with contextlib.redirect_stdout(io.StringIO()):
        assert launcher.launch(arguments(online_mode='host', online_server='127.0.0.1')) == 0
finally:
    launcher.subprocess.Popen = original
assert len(captured) == 1 and captured[0][2]['BB_ONLINE_SERVER'] == '127.0.0.1'
assert server_roots == [(package, '127.0.0.1', package / 'logs')]
assert server_starts == [True] and server_stops == [True]

captured.clear()
backups.clear()


def failed_backup(*args):
    raise OSError('simulated save backup failure')


launcher.create_backup = failed_backup
try:
    with contextlib.redirect_stdout(io.StringIO()):
        launcher.launch(arguments())
    raise AssertionError('backup failure must prevent launching the child')
except OSError as error:
    assert str(error) == 'simulated save backup failure'
assert not captured
print('PASS: installed launcher preserves optimized settings and save profile; offline ignores inherited online address; join selects the explicit private server; host uses the package root; fake child only')
