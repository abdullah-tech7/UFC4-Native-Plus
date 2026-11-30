# SPDX-License-Identifier: GPL-2.0-or-later
"""Private LAN/VPN server lifecycle for the UFC4 launcher."""
import ipaddress
import json
import os
from pathlib import Path
import re
import secrets
import socket
import struct
import subprocess
import sys
import tempfile
import time

TCP_PORTS = (42230, 40443, 40080, 10041, 10744)
UDP_PORTS = (17502,)
DEFAULT_PLAYER_NAME = 'Player 1'
EMPTY_MAP_CAPACITY = 16
EMPTY_MAP_CAVE_SIZE = 53
EMPTY_MAP_LOOKUP_SIGNATURE = (
    '55 48 89 e5 41 57 41 56 41 55 41 54 53 50 8a 16 49 89 f6 84 d2 74 22 '
    '49 8d 4e 01 b8 c5 9d 1c 81 69 c0 93 01 00 01 0f b6 d2 31 d0 0f b6 11 '
    '48 ff c1 84 d2 75 eb 89 c0 eb 05 b8 c5 9d 1c 81 4c 8b 67 28 4c 8b 7f 20 '
    '31 d2 49 f7 f4 49 8b 1c d7 48 85 db 74 75 4d 8d 6e ff eb 1b 66 0f 1f 44 '
    '00 00 4c 89 f6 e8 ?? ?? ?? ?? 85 c0 74 66 48 8b 5b 30 48 85 db 74 54')
EMPTY_MAP_CALL_SIGNATURE = (
    '49 89 f7 48 8b 77 38 48 89 fb 4c 89 ff e8 ?? ?? ?? ?? 84 c0 0f 85 ?? ?? ?? ?? '
    '4c 8d 73 70 4c 89 f7 e8 ?? ?? ?? ?? 48 8b 73 48')
EMPTY_MAP_CALL_OFFSET = 13
EMPTY_MAP_CONSTRUCTOR_SIGNATURE = (
    'b9 01 00 00 00 48 b8 00 00 80 3f 00 00 00 40 c4 e1 f9 6e c1 48 89 47 20 '
    '48 8d 05 ?? ?? ?? ?? 48 89 77 30 c7 47 38 01 00 00 00 48 89 47 08 '
    'c5 fa 7f 47 10 c7 47 28 00 00 00 00 c7 47 40 ff ff ff ff c3')
EMPTY_MAP_GROW_SIGNATURE = (
    '55 48 89 e5 41 57 41 56 41 55 41 54 53 50 49 89 fe 48 8b 7f 30 49 89 f7 '
    '4c 8d 24 f5 00 00 00 00 48 8d 34 f5 08 00 00 00 41 b8 08 00 00 00 31 d2 '
    '45 31 c9 41 8b 4e 38 48 8b 07 ff 50 18 48 89 c7 4c 89 e2 31 f6 49 89 c5 '
    'e8 ?? ?? ?? ?? 4b c7 44 fd 00 ff ff ff ff 4d 8d 66 08 '
    '49 8b 46 10 48 85 c0 0f 84 b0 00 00 00 49 8b 14 24 31 c9 eb 0d 90 49 8b '
    '46 10 48 ff c1 48 39 c1 73 7b 48 8b 34 ca 48 85 f6 74 ef 48 8d 3c ca eb '
    '35 0f 1f 44 00 00 b8 c5 9d 1c 81 31 d2 41 f7 f7 48 8b 46 30 48 89 07 '
    '49 8b 44 d5 00 48 89 46 30 49 89 74 d5 00 49 8b 14 24 48 8b 34 ca 48 8d '
    '3c ca 48 85 f6 74 b0 80 7e 17 00 48 89 f2 79 03 48 8b 16 8a 1a 84 db 74 '
    'be 48 ff c2 b8 c5 9d 1c 81 66 0f 1f 44 00 00 69 c0 93 01 00 01 0f b6 db '
    '31 d8 0f b6 1a 48 ff')
EMPTY_MAP_CAVE_PREFIX = bytes.fromhex('c5 f9 6e c6 c5 f1 ef c9 c4 e2 79 00 c1 c5 fa 7f 07 5d c3')
EMPTY_MAP_CAVE_SUFFIX = bytes.fromhex('55 48 89 e5 48 89 f8 24 f0')
EMPTY_MAP_CAVE_SIGNATURE = (
    EMPTY_MAP_CAVE_PREFIX.hex(' ') + ' ' + ' '.join(['90'] * EMPTY_MAP_CAVE_SIZE)
    + ' ' + EMPTY_MAP_CAVE_SUFFIX.hex(' '))
ASSET_MAP_LOOKUP_SIGNATURE = (
    '55 48 89 e5 41 57 41 56 41 55 41 54 53 50 8a 16 49 89 f4 84 d2 74 32 '
    '49 8d 4c 24 01 b8 c5 9d 1c 81')
ASSET_MAP_CALL_SIGNATURE = (
    '48 89 df 49 8b 06 48 89 45 d0 e8 ?? ?? ?? ?? 84 c0 0f 84 ?? ?? ?? ?? '
    '48 8d 35 ?? ?? ?? ?? 48 89 df 4c 89 7d')
ASSET_MAP_CALL_OFFSET = 10
ASSET_MAP_GUARD_CAVE_SIZE = 11
ASSET_MAP_GUARD_CAVE_PREFIX = bytes.fromhex('4c 89 ef e8 8d 07 85 00 eb 0f')
ASSET_MAP_GUARD_CAVE_PADDING = bytes.fromhex('66 66 2e 0f 1f 84 00 00 00 00 00')
ASSET_MAP_GUARD_CAVE_SUFFIX = bytes.fromhex('41 8b 45 14 4c 8b 6d c8 4d 85 ed 74 27')
ASSET_MAP_GUARD_CAVE_SIGNATURE = (
    ASSET_MAP_GUARD_CAVE_PREFIX.hex(' ') + ' '
    + ASSET_MAP_GUARD_CAVE_PADDING.hex(' ') + ' '
    + ASSET_MAP_GUARD_CAVE_SUFFIX.hex(' '))
ASSET_MAP_RETURN_CAVE_SIZE = 9
ASSET_MAP_RETURN_CAVE_PREFIX = bytes.fromhex('e8 5b 07 85 00 eb 0d')
ASSET_MAP_RETURN_CAVE_PADDING = bytes.fromhex('66 0f 1f 84 00 00 00 00 00')
ASSET_MAP_RETURN_CAVE_SUFFIX = bytes.fromhex('41 8b 45 14 4c 89 ef 4c 89 e6 e8 b1 b9 a5 00 84')
ASSET_MAP_RETURN_CAVE_SIGNATURE = (
    ASSET_MAP_RETURN_CAVE_PREFIX.hex(' ') + ' '
    + ASSET_MAP_RETURN_CAVE_PADDING.hex(' ') + ' '
    + ASSET_MAP_RETURN_CAVE_SUFFIX.hex(' '))


def _relative_jump(source, target):
    displacement = target - (source + 5)
    if not -(1 << 31) <= displacement < (1 << 31):
        raise ValueError('Guest compatibility jump is out of range')
    return b'\xe9' + struct.pack('<i', displacement)


def _relative_call(source, target):
    return b'\xe8' + _relative_jump(source, target)[1:]


def _find_aob(image, segments, pattern, label):
    expression = b''.join(b'.' if token == '??' else re.escape(bytes((int(token, 16),)))
                          for token in pattern.split())
    matches = []
    for start, size, flags in segments:
        if flags & 1:
            matches.extend(start + match.start() for match in
                           re.finditer(expression, image[start:start + size], re.DOTALL))
    if len(matches) != 1:
        raise ValueError(f'UFC4 build does not match the online {label} signature unambiguously.')
    return matches[0]


def online_guest_patch(boot_image):
    """Build online-only guards for empty maps and non-map telemetry responses."""
    boot_image = Path(boot_image)
    data = boot_image.read_bytes()
    if data[:8] != b'BBPROBE5':
        raise ValueError('Unsupported UFC4 boot image for the online compatibility patch.')
    size, _, segment_count, relocation_count, import_count, _ = struct.unpack_from('<6Q', data, 8)
    offset = 56 + 8 + 32
    module_count = struct.unpack_from('<Q', data, offset)[0]
    offset += 8 + module_count * 56
    binding_count = struct.unpack_from('<Q', data, offset)[0]
    offset += 8 + binding_count * 24
    segments = [struct.unpack_from('<3Q', data, offset + index * 24)
                for index in range(segment_count)]
    offset += segment_count * 24 + import_count * 128 + relocation_count * 32
    if len(data) - offset != size:
        raise ValueError('Truncated UFC4 boot image for the online compatibility patch.')
    image = data[offset:]

    def image_bytes(address, length):
        for start, segment_size, flags in segments:
            if flags & 1 and start <= address and address + length <= start + segment_size:
                return image[address:address + length]
        raise ValueError('Online compatibility patch target is not executable.')

    lookup = _find_aob(image, segments, EMPTY_MAP_LOOKUP_SIGNATURE, 'empty-map lookup')
    call_site = _find_aob(image, segments, EMPTY_MAP_CALL_SIGNATURE, 'empty-map caller')
    call_site += EMPTY_MAP_CALL_OFFSET
    call = image_bytes(call_site, 5)
    target = call_site + 5 + struct.unpack('<i', call[1:])[0]
    if call[0] != 0xe8 or target != lookup:
        raise ValueError('UFC4 empty-map caller does not target the matched lookup.')
    constructor = _find_aob(image, segments, EMPTY_MAP_CONSTRUCTOR_SIGNATURE, 'map constructor')
    grow = _find_aob(image, segments, EMPTY_MAP_GROW_SIGNATURE, 'map grow')
    cave = _find_aob(image, segments, EMPTY_MAP_CAVE_SIGNATURE, 'code cave')
    cave += len(EMPTY_MAP_CAVE_PREFIX)
    if image_bytes(cave, EMPTY_MAP_CAVE_SIZE) != b'\x90' * EMPTY_MAP_CAVE_SIZE:
        raise ValueError('UFC4 online compatibility patch cave is occupied.')
    asset_lookup = _find_aob(image, segments, ASSET_MAP_LOOKUP_SIGNATURE, 'asset map lookup')
    asset_call = _find_aob(image, segments, ASSET_MAP_CALL_SIGNATURE, 'asset map caller')
    asset_call += ASSET_MAP_CALL_OFFSET
    call = image_bytes(asset_call, 5)
    target = asset_call + 5 + struct.unpack('<i', call[1:])[0]
    if call[0] != 0xe8 or target != asset_lookup:
        raise ValueError('UFC4 asset map caller does not target the matched lookup.')
    guard_cave = _find_aob(image, segments, ASSET_MAP_GUARD_CAVE_SIGNATURE, 'asset map guard cave')
    guard_cave += len(ASSET_MAP_GUARD_CAVE_PREFIX)
    if image_bytes(guard_cave, ASSET_MAP_GUARD_CAVE_SIZE) != ASSET_MAP_GUARD_CAVE_PADDING:
        raise ValueError('UFC4 asset map guard cave is occupied.')
    return_cave = _find_aob(image, segments, ASSET_MAP_RETURN_CAVE_SIGNATURE, 'asset map return cave')
    return_cave += len(ASSET_MAP_RETURN_CAVE_PREFIX)
    if image_bytes(return_cave, ASSET_MAP_RETURN_CAVE_SIZE) != ASSET_MAP_RETURN_CAVE_PADDING:
        raise ValueError('UFC4 asset map return cave is occupied.')
    return_displacement = return_cave - (guard_cave + 6)
    if not -128 <= return_displacement <= 127:
        raise ValueError('UFC4 asset map return cave is out of rel8 range.')

    wrapper = bytearray(b'\x31\xc0')
    wrapper += b'\x83\x7e\x10\x05\x75\x00'
    wrapper += b'\x48\x83\x7f\x28\x00\x75\x00'
    wrapper += b'\x48\x8b\x77\x48\x48\x8d\x7f\x18'
    wrapper += b'\x6a\x00'
    wrapper += _relative_call(cave + len(wrapper), constructor)
    wrapper += b'\xbe' + struct.pack('<I', EMPTY_MAP_CAPACITY)
    wrapper += _relative_call(cave + len(wrapper), grow)
    wrapper += b'\x58\xc3'
    non_map = len(wrapper)
    wrapper += b'\xb8\x01\x00\x00\x00\xc3'
    normal = len(wrapper)
    wrapper[7] = non_map - 8
    wrapper[14] = normal - 15
    wrapper += _relative_jump(cave + len(wrapper), lookup)
    if len(wrapper) > EMPTY_MAP_CAVE_SIZE:
        raise ValueError('UFC4 online compatibility wrapper exceeds its code cave.')
    wrapper += b'\x90' * (EMPTY_MAP_CAVE_SIZE - len(wrapper))
    asset_guard = bytearray(b'\x83\x7f\x10\x05\x75')
    asset_guard += struct.pack('<b', return_displacement)
    asset_guard += _relative_jump(guard_cave + len(asset_guard), asset_lookup)
    if len(asset_guard) != ASSET_MAP_GUARD_CAVE_SIZE:
        raise ValueError('UFC4 asset map guard exceeds its code cave.')
    asset_return = b'\x31\xc0\xc3' + b'\x90' * (ASSET_MAP_RETURN_CAVE_SIZE - 3)
    writes = ((call_site, _relative_call(call_site, cave)),
              (cave, bytes(wrapper)),
              (asset_call, _relative_call(asset_call, guard_cave)),
              (guard_cave, bytes(asset_guard)),
              (return_cave, asset_return))
    blob = struct.pack('<8sQQ', b'BBPATCH2', 0x400000, len(writes))
    for address, replacement in writes:
        blob += struct.pack('<QQ', address, len(replacement)) + replacement
    patch = boot_image.with_name('online-empty-map.bin')
    temporary = patch.with_suffix('.tmp')
    temporary.write_bytes(blob)
    temporary.replace(patch)
    return patch


def load_settings(path):
    try:
        settings = json.loads(Path(path).read_text(encoding='utf-8'))
    except FileNotFoundError:
        return {}
    except (OSError, ValueError) as error:
        raise ValueError(f'Cannot read launcher settings: {path}') from error
    if not isinstance(settings, dict):
        raise ValueError(f'Launcher settings must be a JSON object: {path}')
    return settings


def save_settings(path, settings):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = None
    try:
        with tempfile.NamedTemporaryFile(mode='w', encoding='utf-8', dir=path.parent,
                                         prefix=path.name + '.', suffix='.tmp', delete=False) as stream:
            temporary = Path(stream.name)
            json.dump(settings, stream, ensure_ascii=False, indent=2)
            stream.write('\n')
            stream.flush()
            os.fsync(stream.fileno())
        temporary.replace(path)
    finally:
        if temporary is not None and temporary.exists():
            temporary.unlink()


def online_player_name(settings_path, configured=None):
    """Return a stable online identity, replacing only blank/untouched defaults."""
    settings = load_settings(settings_path)
    name = settings.get('player_name', DEFAULT_PLAYER_NAME) if configured is None else configured
    if not isinstance(name, str):
        name = DEFAULT_PLAYER_NAME
    if not name.strip() or name == DEFAULT_PLAYER_NAME:
        name = 'UFC4-' + secrets.token_hex(4)
    if settings.get('player_name') != name:
        settings['player_name'] = name
        save_settings(settings_path, settings)
    return name


def private_ipv4(value):
    try:
        address = ipaddress.ip_address(str(value).strip())
    except ValueError as error:
        raise ValueError('Online server must be a numeric IPv4 address.') from error
    if address.version != 4 or address.is_multicast or address.is_unspecified or address.is_reserved:
        raise ValueError('Use a private LAN/VPN IPv4 address, not a public or special address.')
    if not (address.is_private or address.is_loopback or address.is_link_local or
            address in ipaddress.ip_network('100.64.0.0/10')):
        raise ValueError('Only private LAN/VPN and loopback addresses are allowed.')
    return str(address)


def local_ipv4():
    for sock in (socket.socket(socket.AF_INET, socket.SOCK_DGRAM),
                 socket.socket(socket.AF_INET, socket.SOCK_DGRAM)):
        try:
            sock.connect(('192.0.2.1', 9))
            return private_ipv4(sock.getsockname()[0])
        except OSError:
            continue
        finally:
            sock.close()
    return '127.0.0.1'


def available_ports(address, tcp_ports=TCP_PORTS, udp_ports=UDP_PORTS):
    probes = []
    try:
        for port in tcp_ports:
            sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
            sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
            try:
                sock.bind(('0.0.0.0', port))
            except OSError:
                sock.close()
                return False
            probes.append(sock)
        for port in udp_ports:
            sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
            try:
                sock.bind(('0.0.0.0', port))
            except OSError:
                sock.close()
                return False
            probes.append(sock)
        return True
    finally:
        for sock in probes:
            sock.close()


def server_ready(address, tcp_ports=TCP_PORTS, udp_ports=UDP_PORTS):
    for port in tcp_ports:
        try:
            with socket.create_connection((address, port), timeout=.15):
                pass
        except OSError:
            return False
    for port in udp_ports:
        try:
            with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as sock:
                sock.settimeout(.15)
                sock.sendto(b'UFC4 host check', (address, port))
                reply, sender = sock.recvfrom(128)
                if reply != b'UFC4 host check' or sender[0] != address:
                    return False
        except OSError:
            return False
    return True


class PrivateServer:
    def __init__(self, root, address='127.0.0.1', log_dir=None):
        self.root = Path(root).resolve()
        self.address = private_ipv4(address)
        self.script = self.root / 'tools/ufc4_server.py'
        self.log_dir = Path(log_dir) if log_dir else self.root / 'logs'
        self.process = None
        self.log = None
        self.log_path = None

    def start(self, timeout=10):
        if self.process is not None:
            return
        if not self.script.is_file():
            raise RuntimeError(f'Private server is missing: {self.script}')
        if not available_ports(self.address):
            raise RuntimeError('A private-server port is already in use. Close the other host first.')
        self.log_dir.mkdir(parents=True, exist_ok=True)
        self.log_path = self.log_dir / ('server-%d.log' % time.time_ns())
        self.log = self.log_path.open('wb')
        command = [sys.executable, '-B', '-u', str(self.script), '--bind', '0.0.0.0']
        kwargs = {}
        if os.name == 'nt':
            kwargs['creationflags'] = subprocess.CREATE_NEW_PROCESS_GROUP
        else:
            kwargs['start_new_session'] = True
        self.process = subprocess.Popen(command, cwd=self.root, stdin=subprocess.DEVNULL,
                                        stdout=self.log, stderr=subprocess.STDOUT, **kwargs)
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            if self.process.poll() is not None:
                self.stop()
                raise RuntimeError(f'Private server exited during startup. See {self.log_path}')
            if server_ready(self.address):
                return
            time.sleep(.1)
        self.stop()
        raise RuntimeError(f'Private server did not become ready. See {self.log_path}')

    def stop(self):
        if self.process is not None:
            if self.process.poll() is None:
                self.process.terminate()
                try:
                    self.process.wait(timeout=3)
                except subprocess.TimeoutExpired:
                    self.process.kill()
                    self.process.wait()
            self.process = None
        if self.log is not None:
            self.log.close()
            self.log = None

    def __enter__(self):
        self.start()
        return self

    def __exit__(self, exc_type, exc, traceback):
        self.stop()
