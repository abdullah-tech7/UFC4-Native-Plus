import os
from pathlib import Path
import shlex
import socket
import subprocess
import tempfile
import threading
import unittest
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer


ROOT = Path(__file__).resolve().parents[1]


class RedirectHandler(BaseHTTPRequestHandler):
    def do_GET(self):
        self.send_response(302)
        self.send_header("Location", "/done?code=42")
        self.end_headers()

    def log_message(self, *_):
        pass


class OnlineHle(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.temp = None
        provided = os.environ.get("UFC4_ONLINE_NET_TEST")
        if provided:
            cls.binary = Path(provided).resolve()
        else:
            cls.temp = tempfile.TemporaryDirectory(prefix="ufc4-online-hle-")
            suffix = ".exe" if os.name == "nt" else ""
            cls.binary = Path(cls.temp.name) / ("online-net-test" + suffix)
            default_compiler = "clang" if os.name == "nt" else "cc"
            compiler = shlex.split(os.environ.get("UFC4_CC", os.environ.get("CC", default_compiler)))
            command = compiler + [
                "-std=c11", "-O2", "-g", "-Wall", "-Wextra", "-Werror", "-pthread",
                "-I", str(ROOT), "-I", str(ROOT / "src"),
                str(ROOT / "tests/test_online_net.c"), str(ROOT / "src/runtime_net.c"),
                "-o", str(cls.binary),
            ]
            if os.name == "nt":
                command += ["-DUFC4_DONOR_EXTENSION=1", "-lws2_32", "-liphlpapi"]
            result = subprocess.run(command, capture_output=True, text=True, timeout=120)
            if result.returncode:
                raise RuntimeError(result.stdout + result.stderr)
        cls.server = ThreadingHTTPServer(("127.0.0.1", 40443), RedirectHandler)
        cls.thread = threading.Thread(target=cls.server.serve_forever, daemon=True)
        cls.thread.start()

    @classmethod
    def tearDownClass(cls):
        cls.server.shutdown()
        cls.server.server_close()
        cls.thread.join(timeout=5)
        if cls.temp:
            cls.temp.cleanup()

    def run_probe(self, *arguments, env=None):
        result = subprocess.run([str(self.binary), *arguments], capture_output=True,
                                text=True, timeout=20, env=env)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        return result.stdout + result.stderr

    def local_address(self):
        expected = os.environ.get("UFC4_EXPECT_ADDRESS")
        if expected:
            return expected
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as probe:
            probe.connect(("192.0.2.1", 9))
            address = probe.getsockname()[0]
        self.assertNotEqual(address.split(".")[0], "127")
        return address

    def roundtrip(self, peer_mode):
        listener_mode = "--p2p-listen" if peer_mode == "--p2p-peer" else "--listen"
        process = subprocess.Popen([str(self.binary), listener_mode, "43117"],
                                   stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                                   text=True, bufsize=1)
        try:
            ready = ""
            for _ in range(5):
                ready += process.stdout.readline()
                if "READY" in ready:
                    break
            self.assertIn("READY", ready)
            output = self.run_probe(peer_mode, "127.0.0.1", "43117")
            self.assertIn("roundtrip OK", output)
            remaining = process.communicate(timeout=5)[0]
            self.assertEqual(process.returncode, 0, ready + remaining)
            self.assertIn("roundtrip OK", remaining)
        finally:
            if process.poll() is None:
                process.kill()
                process.communicate()

    def test_offline_isolation(self):
        self.assertIn("Offline HLE isolation OK", self.run_probe("--offline"))

    def test_online_identity_netctl_and_resolver(self):
        output = self.run_probe("--hle")
        self.assertIn("Online HLE identity, NetCtl and resolver OK", output)
        expected = os.environ.get("UFC4_EXPECT_ADDRESS")
        if expected:
            self.assertIn(expected + "/", output)
        mask = os.environ.get("UFC4_EXPECT_MASK")
        if mask:
            self.assertIn("/" + mask, output)

    def test_explicit_local_address_and_mask(self):
        address = self.local_address()
        output = self.run_probe("--address", address)
        self.assertIn(address + "/", output)
        mask = os.environ.get("UFC4_EXPECT_MASK") if address == os.environ.get("UFC4_EXPECT_ADDRESS") else None
        if mask:
            self.assertIn(address + "/" + mask, output)

    def test_server_route_selects_local_interface(self):
        address = self.local_address()
        self.assertIn(address + "/", self.run_probe("--route-server", address))

    def test_invalid_server_is_rejected(self):
        self.assertIn("Invalid server address rejected", self.run_probe("--reject-server", "0.0.0.0"))

    def test_non_local_address_is_rejected(self):
        self.assertIn("Non-local advertised address rejected",
                      self.run_probe("--reject-address", "203.0.113.9"))

    def test_udp_p2p_and_http(self):
        self.assertIn("Online runtime ABI checks OK", self.run_probe())
        self.roundtrip("--peer")
        self.roundtrip("--p2p-peer")
        self.assertIn("Online runtime ABI checks OK", self.run_probe("--http"))


if __name__ == "__main__":
    unittest.main()
