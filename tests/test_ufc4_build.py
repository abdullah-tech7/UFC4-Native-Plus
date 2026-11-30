# SPDX-License-Identifier: GPL-2.0-or-later
import sys
from pathlib import Path
import tempfile
import unittest
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'tools'))
import build_ufc4


class BuildEntrypointTests(unittest.TestCase):
    def test_builds_offline_and_online_entries(self):
        with tempfile.TemporaryDirectory() as directory:
            out = Path(directory) / 'out'
            argv = ['build_ufc4.py', '--compiler', 'clang.exe',
                    '--donor', 'donor.exe', '--out', str(out)]
            with mock.patch.object(sys, 'argv', argv), \
                 mock.patch.object(build_ufc4.subprocess, 'run') as run, \
                 mock.patch.object(build_ufc4, 'link'):
                build_ufc4.main()
        commands = [call.args[0] for call in run.call_args_list]
        offline = [command for command in commands
                   if str(build_ufc4.SOURCE / 'tools/ufc4_entry.c') in command]
        online = [command for command in commands
                  if str(build_ufc4.SOURCE / 'tools/ufc4_online_entry.c') in command]
        self.assertEqual(len(offline), 1)
        self.assertEqual(len(online), 1)
        self.assertEqual(Path(offline[0][-1]), out / 'UFC4.exe')
        self.assertEqual(Path(online[0][-1]), out / 'UFC4Online.exe')
        for library in ('-lws2_32', '-lshell32', '-lole32'):
            self.assertIn(library, online[0])


if __name__ == '__main__':
    unittest.main()
