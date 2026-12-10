"""End-to-end: real SOCKS5 server + real HTTP API, simulated phone, everything on 127.0.0.1."""
import json
import socket
import struct
import tempfile
import threading
import time
import unittest
import urllib.error
import urllib.request

from mpf import config
from mpf.__main__ import Farm
from mpf.farm import PhoneRuntime
from mpf.netio import Direct
from tests.fakes import FakeControl

KEY = "test-key-0123456789abcdef"


def free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


def echo_server():
    srv = socket.socket()
    srv.bind(("127.0.0.1", 0))
    srv.listen()

    def serve():
        while True:
            try:
                conn, _ = srv.accept()
            except OSError:
                return
            threading.Thread(target=lambda c=conn: [c.sendall(d) for d in iter(lambda: c.recv(4096), b"")],
                             daemon=True).start()
    threading.Thread(target=serve, daemon=True).start()
    return srv


def socks_connect(port, user, password, dst):
    s = socket.create_connection(("127.0.0.1", port), timeout=10)
    s.sendall(b"\x05\x01\x02")
    if s.recv(2) != b"\x05\x02":
        return s, None
    s.sendall(b"\x01" + bytes([len(user)]) + user + bytes([len(password)]) + password)
    if s.recv(2) != b"\x01\x00":
        return s, "auth"
    s.sendall(b"\x05\x01\x00\x01" + socket.inet_aton(dst[0]) + struct.pack(">H", dst[1]))
    reply = s.recv(10)
    return s, reply[1]


class FarmTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory()
        cls.api_port, cls.socks_port = free_port(), free_port()
        data = {"farm": {"listen": "127.0.0.1", "api_port": cls.api_port, "api_key": KEY, "socks_user": "u",
                         "socks_password": "secret-pass", "state_dir": cls.tmp.name, "adb": "/bin/false",
                         "heal_reboot": False},
                "phone": [{"name": "sim", "serial": "SIM0001", "socks_port": cls.socks_port, "interface": "lo"}]}
        cls.settings = config.parse(data)
        cls.ctl = FakeControl([f"203.0.113.{i}" for i in range(1, 50)])
        rt = PhoneRuntime(cls.settings.phones[0], cls.settings, control=cls.ctl, factory=Direct(), check=cls.ctl.check)
        cls.rt = rt
        cls.farm = Farm(cls.settings, {"sim": rt})
        cls.farm.start()
        cls.echo = echo_server()
        time.sleep(0.3)

    @classmethod
    def tearDownClass(cls):
        cls.farm.shutdown()
        cls.echo.close()
        cls.tmp.cleanup()

    def call(self, method, path, body=None, key=KEY):
        req = urllib.request.Request(f"http://127.0.0.1:{self.api_port}{path}", method=method,
                                     data=json.dumps(body or {}).encode() if method == "POST" else None,
                                     headers={"X-API-Key": key} if key else {})
        try:
            with urllib.request.urlopen(req, timeout=20) as r:
                return r.status, json.load(r)
        except urllib.error.HTTPError as e:
            with e:
                return e.code, json.loads(e.read() or b"{}")

    def test_1_not_ready_fails_closed(self):
        self.rt.ready.clear()
        self.rt.wait_ready = lambda timeout: self.rt.ready.wait(0.2)
        s, rep = socks_connect(self.socks_port, b"u", b"secret-pass", self.echo.getsockname())
        s.close()
        self.assertEqual(rep, 3)  # network unreachable: never falls back to the PC's line
        del self.rt.wait_ready

    def test_2_heal_marks_ready_and_proxy_relays(self):
        self.rt.heal_tick()
        self.assertTrue(self.rt.ready.is_set())
        self.assertEqual(self.rt.ip, "203.0.113.1")
        s, rep = socks_connect(self.socks_port, b"u", b"secret-pass", self.echo.getsockname())
        self.assertEqual(rep, 0)
        s.sendall(b"hello farm")
        self.assertEqual(s.recv(100), b"hello farm")
        s.close()

    def test_3_wrong_password_rejected(self):
        s, rep = socks_connect(self.socks_port, b"u", b"wrong", self.echo.getsockname())
        s.close()
        self.assertEqual(rep, "auth")

    def test_4_api_auth(self):
        self.assertEqual(self.call("GET", "/api/health", key=None)[0], 200)
        self.assertEqual(self.call("GET", "/api/phones", key=None)[0], 401)
        self.assertEqual(self.call("GET", "/api/phones", key="wrong")[0], 401)
        code, body = self.call("GET", "/api/phones")
        self.assertEqual(code, 200)
        self.assertEqual(body["phones"][0]["name"], "sim")
        self.assertNotIn("secret-pass", json.dumps(body))  # credentials never leave the config

    def test_5_rotate_lock_unlock(self):
        self.rt.heal_tick()
        code, r = self.call("POST", "/api/phones/sim/rotate", {"by": "test"})
        self.assertEqual(code, 200, r)
        self.assertTrue(r["ok"])
        self.assertNotEqual(r["new_ip"], r["old_ip"])
        code, lk = self.call("POST", "/api/phones/sim/lock", {"owner": "job", "ttl": 60})
        self.assertTrue(lk["ok"])
        code, r = self.call("POST", "/api/phones/sim/rotate", {})
        self.assertEqual(code, 409)                       # locked: IP stays the same for the job
        code, r = self.call("POST", "/api/phones/sim/rotate", {"token": lk["token"]})
        self.assertTrue(r["ok"])                          # the lock holder may rotate
        self.assertEqual(self.call("POST", "/api/phones/sim/unlock", {"token": "bad"})[0], 409)
        self.assertEqual(self.call("POST", "/api/phones/sim/unlock", {"token": lk["token"]})[0], 200)

    def test_6_battery_hold(self):
        self.rt.adb_state = "device"
        self.rt.cfg.battery.enabled = True
        self.ctl.battery = 62
        self.rt.battery_tick()
        self.assertEqual(self.ctl.charging_value, "0")
        self.ctl.battery = 49
        self.rt.battery_tick()
        self.assertEqual(self.ctl.charging_value, "1")
        self.rt.cfg.battery.enabled = False

    def test_7_panel_served(self):
        with urllib.request.urlopen(f"http://127.0.0.1:{self.api_port}/", timeout=5) as r:
            self.assertIn(b"Mobile Proxy Farm", r.read())


if __name__ == "__main__":
    unittest.main()
