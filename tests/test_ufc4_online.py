# SPDX-License-Identifier: GPL-2.0-or-later
import contextlib
import io
import json
import os
import struct
import sys
from pathlib import Path
import tempfile
from types import SimpleNamespace
import unittest
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'tools'))
import ufc4_launcher
import ufc4_online


class AddressTests(unittest.TestCase):
    def test_private_addresses(self):
        for value in ('127.0.0.1', '192.168.1.20', '10.0.0.8', '100.64.0.1'):
            self.assertEqual(ufc4_online.private_ipv4(value), value)

    def test_rejects_public_and_special_addresses(self):
        for value in ('8.8.8.8', '0.0.0.0', '224.0.0.1', '::1', 'hostname'):
            with self.assertRaises(ValueError):
                ufc4_online.private_ipv4(value)


class PlayerNameTests(unittest.TestCase):
    def test_explicit_name_is_preserved_and_persisted(self):
        with tempfile.TemporaryDirectory() as directory:
            settings = Path(directory) / 'launcher.json'
            settings.write_text(json.dumps({'player_name': 'Rival', 'other': 7}), encoding='utf-8')
            self.assertEqual(ufc4_online.online_player_name(settings), 'Rival')
            self.assertEqual(ufc4_online.online_player_name(settings, 'Champion'), 'Champion')
            self.assertEqual(json.loads(settings.read_text(encoding='utf-8')),
                             {'player_name': 'Champion', 'other': 7})

    def test_blank_and_untouched_default_generate_stable_names(self):
        for configured in ('', '   ', 'Player 1'):
            with self.subTest(configured=configured), tempfile.TemporaryDirectory() as directory:
                settings = Path(directory) / 'launcher.json'
                settings.write_text(json.dumps({'player_name': configured}), encoding='utf-8')
                with mock.patch.object(ufc4_online.secrets, 'token_hex', return_value='0123abcd') as token:
                    name = ufc4_online.online_player_name(settings)
                    self.assertEqual(name, 'UFC4-0123abcd')
                    self.assertEqual(ufc4_online.online_player_name(settings), name)
                token.assert_called_once_with(4)
                self.assertEqual(json.loads(settings.read_text(encoding='utf-8'))['player_name'], name)

    def test_distinct_settings_files_generate_distinct_names(self):
        with tempfile.TemporaryDirectory() as directory:
            first = Path(directory) / 'first.json'
            second = Path(directory) / 'second.json'
            with mock.patch.object(ufc4_online.secrets, 'token_hex', side_effect=('0123abcd', '89abcdef')):
                first_name = ufc4_online.online_player_name(first)
                second_name = ufc4_online.online_player_name(second)
            self.assertEqual((first_name, second_name), ('UFC4-0123abcd', 'UFC4-89abcdef'))
            self.assertEqual(ufc4_online.online_player_name(first), first_name)
            self.assertEqual(ufc4_online.online_player_name(second), second_name)

    def test_invalid_settings_are_not_silently_replaced(self):
        with tempfile.TemporaryDirectory() as directory:
            settings = Path(directory) / 'launcher.json'
            settings.write_text('{broken', encoding='utf-8')
            with self.assertRaises(ValueError):
                ufc4_online.online_player_name(settings)
            self.assertEqual(settings.read_text(encoding='utf-8'), '{broken')


class GuestPatchTests(unittest.TestCase):
    LAYOUT = {'lookup': 0x142cc60, 'call': 0x12224a4, 'constructor': 0x5ba210,
              'grow': 0x12d6d0, 'cave': 0x2e2350b, 'asset_lookup': 0x142cd50,
              'asset_call': 0x9d1193, 'asset_guard_cave': 0x9d1265,
              'asset_return_cave': 0x9d1297}
    ASSET_CALL_OFFSET = 10
    ASSET_GUARD_PREFIX = bytes.fromhex('4c 89 ef e8 8d 07 85 00 eb 0f')
    ASSET_GUARD_PADDING = bytes.fromhex('66 66 2e 0f 1f 84 00 00 00 00 00')
    ASSET_GUARD_SUFFIX = bytes.fromhex('41 8b 45 14 4c 8b 6d c8 4d 85 ed 74 27')
    ASSET_RETURN_PREFIX = bytes.fromhex('e8 5b 07 85 00 eb 0d')
    ASSET_RETURN_PADDING = bytes.fromhex('66 0f 1f 84 00 00 00 00 00')
    ASSET_RETURN_SUFFIX = bytes.fromhex('41 8b 45 14 4c 89 ef 4c 89 e6 e8 b1 b9 a5 00 84')

    @staticmethod
    def aob_bytes(pattern):
        return bytes(0 if token == '??' else int(token, 16) for token in pattern.split())

    def boot_image(self, path, **layout):
        addresses = {**self.LAYOUT, **layout}
        lookup, call = addresses['lookup'], addresses['call']
        constructor, grow, cave = (addresses[name] for name in ('constructor', 'grow', 'cave'))
        caller = bytearray(self.aob_bytes(ufc4_online.EMPTY_MAP_CALL_SIGNATURE))
        struct.pack_into('<i', caller, ufc4_online.EMPTY_MAP_CALL_OFFSET + 1,
                         lookup - (call + 5))
        asset_lookup, asset_call = (addresses[name] for name in ('asset_lookup', 'asset_call'))
        guard_cave, return_cave = (addresses[name]
                                   for name in ('asset_guard_cave', 'asset_return_cave'))
        asset_caller = bytearray(self.aob_bytes(ufc4_online.ASSET_MAP_CALL_SIGNATURE))
        struct.pack_into('<i', asset_caller, self.ASSET_CALL_OFFSET + 1,
                         asset_lookup - (asset_call + 5))
        guard_padding = (self.ASSET_GUARD_PREFIX + self.ASSET_GUARD_PADDING
                         + self.ASSET_GUARD_SUFFIX)
        return_padding = (self.ASSET_RETURN_PREFIX + self.ASSET_RETURN_PADDING
                          + self.ASSET_RETURN_SUFFIX)
        blocks = ((lookup, self.aob_bytes(ufc4_online.EMPTY_MAP_LOOKUP_SIGNATURE)),
                  (call - ufc4_online.EMPTY_MAP_CALL_OFFSET, caller),
                  (constructor, self.aob_bytes(ufc4_online.EMPTY_MAP_CONSTRUCTOR_SIGNATURE)),
                  (grow, self.aob_bytes(ufc4_online.EMPTY_MAP_GROW_SIGNATURE)),
                  (cave - len(ufc4_online.EMPTY_MAP_CAVE_PREFIX),
                   self.aob_bytes(ufc4_online.EMPTY_MAP_CAVE_SIGNATURE)),
                  (asset_lookup, self.aob_bytes(ufc4_online.ASSET_MAP_LOOKUP_SIGNATURE)),
                  (asset_call - self.ASSET_CALL_OFFSET, asset_caller),
                  (guard_cave - len(self.ASSET_GUARD_PREFIX), guard_padding),
                  (return_cave - len(self.ASSET_RETURN_PREFIX), return_padding))
        size = max(address + len(block) for address, block in blocks)
        header = struct.pack('<8s6Q', b'BBPROBE5', size, 0, 1, 0, 0, 1)
        header += struct.pack('<Q', 0) + struct.pack('<4Q', 0, 0, 0, 0)
        header += struct.pack('<Q', 0) + struct.pack('<Q', 0)
        header += struct.pack('<3Q', 0, size, 5)
        with path.open('wb') as stream:
            stream.write(header)
            for address, block in blocks:
                stream.seek(len(header) + address)
                stream.write(block)
        return path, addresses

    @staticmethod
    def patch_writes(patch):
        blob = patch.read_bytes()
        writes = {}
        cursor = 24
        for _ in range(struct.unpack_from('<Q', blob, 16)[0]):
            address, length = struct.unpack_from('<QQ', blob, cursor)
            cursor += 16
            writes[address] = blob[cursor:cursor + length]
            cursor += length
        return blob, writes, cursor

    def test_constructor_signature_initializes_empty_inner_map(self):
        expected = bytes.fromhex(
            'b9 01 00 00 00 48 b8 00 00 80 3f 00 00 00 40 c4 e1 f9 6e c1 '
            '48 89 47 20 48 8d 05 00 00 00 00 48 89 77 30 c7 47 38 01 00 00 00 '
            '48 89 47 08 c5 fa 7f 47 10 c7 47 28 00 00 00 00 '
            'c7 47 40 ff ff ff ff c3')
        self.assertEqual(self.aob_bytes(ufc4_online.EMPTY_MAP_CONSTRUCTOR_SIGNATURE),
                         expected)

    def test_empty_map_wrapper_skips_non_map_container(self):
        with tempfile.TemporaryDirectory() as directory:
            boot, addresses = self.boot_image(Path(directory) / 'boot.bin')
            _, writes, _ = self.patch_writes(ufc4_online.online_guest_patch(boot))
            wrapper = writes[addresses['cave']]
            self.assertEqual(wrapper[:8], b'\x31\xc0\x83\x7e\x10\x05\x75\x22')
            non_map = 8 + struct.unpack('<b', wrapper[7:8])[0]
            self.assertEqual(wrapper[non_map:non_map + 6], b'\xb8\x01\x00\x00\x00\xc3')
            self.assertEqual(wrapper[8:15], b'\x48\x83\x7f\x28\x00\x75\x21')
            normal = 15 + struct.unpack('<b', wrapper[14:15])[0]
            self.assertEqual(wrapper[normal:normal + 5],
                             ufc4_online._relative_jump(addresses['cave'] + normal,
                                                        addresses['lookup']))

    def test_empty_map_wrapper_passes_embedded_map_allocator(self):
        with tempfile.TemporaryDirectory() as directory:
            boot, addresses = self.boot_image(Path(directory) / 'boot.bin')
            _, writes, _ = self.patch_writes(ufc4_online.online_guest_patch(boot))
            wrapper = writes[addresses['cave']]
            self.assertEqual(wrapper[15:23], b'\x48\x8b\x77\x48\x48\x8d\x7f\x18')
            self.assertEqual(wrapper[23:25], b'\x6a\x00')

    def test_asset_map_lookup_skips_non_map_response(self):
        with tempfile.TemporaryDirectory() as directory:
            boot, addresses = self.boot_image(Path(directory) / 'boot.bin')
            _, writes, _ = self.patch_writes(ufc4_online.online_guest_patch(boot))
            call = addresses['asset_call']
            guard = addresses['asset_guard_cave']
            return_cave = addresses['asset_return_cave']
            self.assertEqual(writes[call],
                             ufc4_online._relative_call(call, guard))
            displacement = return_cave - (guard + 6)
            self.assertEqual(writes[guard][:6],
                             b'\x83\x7f\x10\x05\x75' + struct.pack('<b', displacement))
            self.assertEqual(writes[guard][6:],
                             ufc4_online._relative_jump(guard + 6, addresses['asset_lookup']))
            self.assertEqual(writes[return_cave][:3], b'\x31\xc0\xc3')

    def test_builds_guarded_lookup_without_touching_offline_image(self):
        with tempfile.TemporaryDirectory() as directory:
            boot, addresses = self.boot_image(Path(directory) / 'boot.bin')
            original = boot.read_bytes()
            patch = ufc4_online.online_guest_patch(boot)
            blob, writes, cursor = self.patch_writes(patch)
            self.assertEqual(boot.read_bytes(), original)
            self.assertEqual(blob[:8], b'BBPATCH2')
            self.assertEqual(struct.unpack_from('<QQ', blob, 8), (0x400000, 5))
            self.assertEqual(sum(map(len, writes.values())), 83)
            self.assertEqual(cursor, len(blob))
            call, cave = addresses['call'], addresses['cave']
            self.assertEqual(set(writes), {call, cave, addresses['asset_call'],
                                           addresses['asset_guard_cave'],
                                           addresses['asset_return_cave']})
            self.assertEqual(writes[call], ufc4_online._relative_call(call, cave))
            wrapper = writes[cave]
            self.assertEqual(len(wrapper), ufc4_online.EMPTY_MAP_CAVE_SIZE)
            self.assertEqual(wrapper[:8], b'\x31\xc0\x83\x7e\x10\x05\x75\x22')
            self.assertEqual(wrapper[8:15], b'\x48\x83\x7f\x28\x00\x75\x21')
            self.assertEqual(wrapper[15:23], b'\x48\x8b\x77\x48\x48\x8d\x7f\x18')
            self.assertEqual(wrapper[23:25], b'\x6a\x00')
            self.assertEqual(wrapper[25:30],
                             ufc4_online._relative_call(cave + 25, addresses['constructor']))
            self.assertEqual(wrapper[30:35],
                             b'\xbe' + struct.pack('<I', ufc4_online.EMPTY_MAP_CAPACITY))
            self.assertEqual(wrapper[35:40],
                             ufc4_online._relative_call(cave + 35, addresses['grow']))
            self.assertEqual(wrapper[40:42], b'\x58\xc3')
            self.assertEqual(wrapper[42:48], b'\xb8\x01\x00\x00\x00\xc3')
            self.assertEqual(wrapper[48:53],
                             ufc4_online._relative_jump(cave + 48, addresses['lookup']))

    def test_locates_relocated_signatures_and_rebases_wrapper_calls(self):
        layout = {'lookup': 0x1500000, 'call': 0x1300000, 'constructor': 0x1510000,
                  'grow': 0x1400000, 'cave': 0x2e30000, 'asset_lookup': 0x1511000,
                  'asset_call': 0x1301000, 'asset_guard_cave': 0x13010d2,
                  'asset_return_cave': 0x1301104}
        with tempfile.TemporaryDirectory() as directory:
            boot, addresses = self.boot_image(Path(directory) / 'boot.bin', **layout)
            _, writes, _ = self.patch_writes(ufc4_online.online_guest_patch(boot))
            self.assertEqual(set(writes), {addresses['call'], addresses['cave'],
                                           addresses['asset_call'], addresses['asset_guard_cave'],
                                           addresses['asset_return_cave']})
            wrapper = writes[addresses['cave']]
            self.assertEqual(wrapper[25:30],
                             ufc4_online._relative_call(addresses['cave'] + 25,
                                                        addresses['constructor']))
            self.assertEqual(wrapper[35:40],
                             ufc4_online._relative_call(addresses['cave'] + 35,
                                                        addresses['grow']))
            self.assertEqual(wrapper[48:53],
                             ufc4_online._relative_jump(addresses['cave'] + 48,
                                                        addresses['lookup']))
            asset_call, guard, return_cave = (addresses[name] for name in
                                              ('asset_call', 'asset_guard_cave',
                                               'asset_return_cave'))
            displacement = return_cave - (guard + 6)
            self.assertEqual(writes[asset_call], ufc4_online._relative_call(asset_call, guard))
            self.assertEqual(writes[guard][:6],
                             b'\x83\x7f\x10\x05\x75' + struct.pack('<b', displacement))
            self.assertEqual(writes[guard][6:],
                             ufc4_online._relative_jump(guard + 6, addresses['asset_lookup']))
            self.assertEqual(writes[return_cave][:3], b'\x31\xc0\xc3')

    def test_rejects_an_ambiguous_lookup_signature(self):
        with tempfile.TemporaryDirectory() as directory:
            boot, addresses = self.boot_image(Path(directory) / 'boot.bin')
            signature = self.aob_bytes(ufc4_online.EMPTY_MAP_LOOKUP_SIGNATURE)
            with boot.open('r+b') as stream:
                stream.seek(136 + addresses['lookup'] + 0x100000)
                stream.write(signature)
            with self.assertRaises(ValueError):
                ufc4_online.online_guest_patch(boot)

    def test_ignores_partial_grow_signature_matches(self):
        with tempfile.TemporaryDirectory() as directory:
            boot, addresses = self.boot_image(Path(directory) / 'boot.bin')
            prefix = self.aob_bytes(ufc4_online.EMPTY_MAP_GROW_SIGNATURE)[:90]
            with boot.open('r+b') as stream:
                stream.seek(136 + addresses['lookup'] + 0x1000)
                stream.write(prefix + b'\xcc' * 150)
            patch = ufc4_online.online_guest_patch(boot)
            _, writes, _ = self.patch_writes(patch)
            self.assertEqual(set(writes), {addresses['call'], addresses['cave'],
                                           addresses['asset_call'], addresses['asset_guard_cave'],
                                           addresses['asset_return_cave']})

    def test_rejects_a_caller_targeting_another_function(self):
        with tempfile.TemporaryDirectory() as directory:
            boot, addresses = self.boot_image(Path(directory) / 'boot.bin')
            with boot.open('r+b') as stream:
                stream.seek(136 + addresses['call'] + ufc4_online.EMPTY_MAP_CALL_OFFSET + 1)
                stream.write(struct.pack('<i', addresses['lookup'] + 0x1000
                                         - (addresses['call'] + 5)))
            with self.assertRaises(ValueError):
                ufc4_online.online_guest_patch(boot)

    def test_rejects_an_occupied_cave(self):
        with tempfile.TemporaryDirectory() as directory:
            boot, addresses = self.boot_image(Path(directory) / 'boot.bin')
            with boot.open('r+b') as stream:
                stream.seek(136 + addresses['cave'])
                stream.write(b'\xcc')
            with self.assertRaises(ValueError):
                ufc4_online.online_guest_patch(boot)

    def test_rejects_an_occupied_asset_guard_cave(self):
        with tempfile.TemporaryDirectory() as directory:
            boot, addresses = self.boot_image(Path(directory) / 'boot.bin')
            with boot.open('r+b') as stream:
                stream.seek(136 + addresses['asset_guard_cave'])
                stream.write(b'\xcc')
            with self.assertRaises(ValueError):
                ufc4_online.online_guest_patch(boot)

    def test_rejects_an_occupied_asset_return_cave(self):
        with tempfile.TemporaryDirectory() as directory:
            boot, addresses = self.boot_image(Path(directory) / 'boot.bin')
            with boot.open('r+b') as stream:
                stream.seek(136 + addresses['asset_return_cave'])
                stream.write(b'\xcc')
            with self.assertRaises(ValueError):
                ufc4_online.online_guest_patch(boot)

    def test_rejects_an_unexpected_game_build(self):
        with tempfile.TemporaryDirectory() as directory:
            boot, addresses = self.boot_image(Path(directory) / 'boot.bin')
            with boot.open('r+b') as stream:
                stream.seek(136 + addresses['lookup'])
                stream.write(b'\x90')
            with self.assertRaises(ValueError):
                ufc4_online.online_guest_patch(boot)


class LauncherPlayerNameTests(unittest.TestCase):
    def launch(self, root, settings, mode, player_name=None, module_root=None):
        cache = root / 'cache'
        cache.mkdir()
        (cache / 'link.json').write_text('{"fs_loads_patched": []}', encoding='utf-8')
        binary = root / 'bin/ufc4-runtime.exe'
        binary.parent.mkdir()
        binary.write_bytes(b'runtime')
        binary.with_suffix('.link.json').write_text(
            json.dumps({'output_sha256': ufc4_launcher.digest(binary)}), encoding='utf-8')
        args = SimpleNamespace(game=root / 'game', prepare_only=False, timeout=0,
                               online_mode=mode, online_server='127.0.0.1',
                               settings=settings, player_name=player_name)
        process = mock.Mock()
        process.wait.return_value = 0
        server = mock.Mock()
        with mock.patch.object(ufc4_launcher, 'ROOT', root), \
             mock.patch.object(ufc4_launcher, 'MODULE_ROOT', module_root or root), \
             mock.patch.object(ufc4_launcher, 'PrivateServer', return_value=server) as private_server, \
             mock.patch.object(ufc4_launcher, 'prepare_game', return_value=(cache, {'title': 'UFC 4', 'version': 'test'})), \
             mock.patch.object(ufc4_launcher, 'launch_guard', return_value=contextlib.nullcontext()), \
             mock.patch.object(ufc4_launcher, 'create_backup', return_value=None), \
             mock.patch.object(ufc4_launcher.subprocess, 'Popen', return_value=process) as popen, \
             mock.patch.object(ufc4_launcher, 'online_guest_patch',
                               return_value=root / 'online-empty-map.bin') as guest_patch, \
             mock.patch.dict(os.environ, {}, clear=True), \
             contextlib.redirect_stdout(io.StringIO()):
            self.assertEqual(ufc4_launcher.launch(args), 0)
        self.last_command = popen.call_args.args[0]
        self.guest_patch = guest_patch
        self.server = server
        self.private_server = private_server
        return popen.call_args.kwargs['env']

    def test_offline_keeps_default_without_writing_settings(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            settings = root / 'launcher.json'
            settings.write_text('{"player_name": "Offline Champion"}', encoding='utf-8')
            env = self.launch(root, settings, 'offline', 'Ignored online name')
            self.assertEqual(env['BB_USER_NAME'], 'Player 1')
            self.assertNotIn('BB_ONLINE_SERVER', env)
            self.assertNotIn('--patches', self.last_command)
            self.guest_patch.assert_not_called()
            self.assertEqual(json.loads(settings.read_text(encoding='utf-8'))['player_name'],
                             'Offline Champion')

    def test_online_uses_persisted_generated_name(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            settings = root / 'launcher.json'
            settings.write_text('{"player_name": "Player 1"}', encoding='utf-8')
            with mock.patch.object(ufc4_online.secrets, 'token_hex', return_value='0123abcd'):
                env = self.launch(root, settings, 'join')
            self.assertEqual(env['BB_USER_NAME'], 'UFC4-0123abcd')
            self.assertEqual(env['BB_ONLINE_SERVER'], '127.0.0.1')
            self.assertIn('--patches', self.last_command)
            self.guest_patch.assert_called_once()
            self.assertEqual(json.loads(settings.read_text(encoding='utf-8'))['player_name'],
                             'UFC4-0123abcd')

    def test_online_keeps_saved_explicit_name(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            settings = root / 'launcher.json'
            settings.write_text('{"player_name": "Saved Champion"}', encoding='utf-8')
            env = self.launch(root, settings, 'join')
            self.assertEqual(env['BB_USER_NAME'], 'Saved Champion')
            self.assertEqual(json.loads(settings.read_text(encoding='utf-8'))['player_name'],
                             'Saved Champion')

    def test_online_cli_name_overrides_settings(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            settings = root / 'launcher.json'
            env = self.launch(root, settings, 'join', 'CLI Champion')
            self.assertEqual(env['BB_USER_NAME'], 'CLI Champion')
            self.assertEqual(json.loads(settings.read_text(encoding='utf-8'))['player_name'],
                             'CLI Champion')

    def test_host_uses_module_root_for_source_and_packaged_layouts(self):
        with tempfile.TemporaryDirectory() as directory:
            base = Path(directory)
            source_root = base / 'source'
            package_root = base / 'package'
            for root, module_root in ((source_root / 'tools', source_root),
                                      (package_root, package_root)):
                with self.subTest(root=root):
                    root.mkdir(parents=True)
                    settings = module_root / 'launcher.json'
                    self.launch(root, settings, 'host', module_root=module_root)
                    self.private_server.assert_called_once_with(
                        module_root, '127.0.0.1', root / 'logs')
                    self.server.start.assert_called_once_with()
                    self.server.stop.assert_called_once_with()
                    self.private_server.reset_mock()

    def test_launcher_uses_verified_low_latency_defaults(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            env = self.launch(root, root / 'launcher.json', 'offline')
        expected = {
            'BB_ALPHA_TO_MASK': '1', 'SHADPS4_BC_MODE': '3', 'BB_FPS_LIMIT': '90',
            'BB_LANGUAGE': '8', 'BB_INTERNAL_WIDTH': '2560', 'BB_INTERNAL_HEIGHT': '1440',
            'BB_FULLSCREEN': '1', 'BB_READBACKS': '2', 'BB_READBACK_LINEAR': '1',
            'BB_GPU_WRITE_TWINS': '0', 'BB_PREUPLOAD': '1', 'BB_WRITE_WINDOW': '0',
            'BB_WRITE_STEP': '0', 'BB_NEO': '1', 'BB_PATCH_SHADERS': '0',
            'BB_HEAP_HOOKS': '0', 'BB_HONEST_LABELS': '1', 'BB_PRESENT_MODE': 'Fifo',
            'BB_FRAMES_AHEAD': '2', 'BB_PREP_WORKERS': '6', 'BB_CROWD_CULL': '1',
            'BB_ANISO': '16', 'BB_UPSCALER': 'off',
        }
        for key, value in expected.items():
            self.assertEqual(env.get(key), value, key)


class ServerLifecycleTests(unittest.TestCase):
    def test_starts_and_stops_owned_process(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            (root / 'tools').mkdir()
            (root / 'tools/ufc4_server.py').write_text('', encoding='utf-8')
            process = mock.Mock()
            process.poll.return_value = None
            with mock.patch.object(ufc4_online, 'available_ports', return_value=True), \
                 mock.patch.object(ufc4_online, 'server_ready', return_value=True), \
                 mock.patch.object(ufc4_online.subprocess, 'Popen', return_value=process) as popen:
                server = ufc4_online.PrivateServer(root, '127.0.0.1')
                server.start()
                self.assertIs(server.process, process)
                self.assertTrue(server.log_path.is_file())
                self.assertEqual(popen.call_args.args[0][-1], '0.0.0.0')
                server.stop()
            process.terminate.assert_called_once_with()
            process.wait.assert_called_once_with(timeout=3)
            self.assertIsNone(server.process)
            self.assertIsNone(server.log)

    def test_missing_server_fails_before_process_start(self):
        with tempfile.TemporaryDirectory() as directory:
            with mock.patch.object(ufc4_online.subprocess, 'Popen') as popen:
                with self.assertRaises(RuntimeError):
                    ufc4_online.PrivateServer(directory).start()
                popen.assert_not_called()


if __name__ == '__main__':
    unittest.main()
