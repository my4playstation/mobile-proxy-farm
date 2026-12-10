import os
import tempfile
import unittest

from mpf import battery, config, dns, ipcheck, rotation
from mpf.history import IpHistory
from tests.fakes import FakeControl


def no_sleep(_):
    pass


class ConfigTests(unittest.TestCase):
    def base(self, **farm):
        return {"farm": farm, "phone": [{"name": "p1", "serial": "S1", "socks_port": 1080, "interface": "usb0"}]}

    def test_loopback_needs_no_secrets(self):
        s = config.parse(self.base())
        self.assertTrue(s.loopback_only)
        self.assertEqual(s.phones[0].battery.low, 50)

    def test_open_listen_requires_credentials(self):
        with self.assertRaises(config.ConfigError):
            config.parse(self.base(listen="0.0.0.0"))
        with self.assertRaises(config.ConfigError):
            config.parse(self.base(listen="0.0.0.0", api_key="k" * 20))
        config.parse(self.base(listen="0.0.0.0", api_key="k" * 20, socks_user="u", socks_password="p" * 8))

    def test_duplicates_and_typos_rejected(self):
        data = self.base()
        data["phone"].append(dict(data["phone"][0]))
        with self.assertRaises(config.ConfigError):
            config.parse(data)
        with self.assertRaises(config.ConfigError):
            config.parse({"farm": {"lisen": "x"}, "phone": self.base()["phone"]})

    def test_example_config_is_valid(self):
        root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
        s = config.load(os.path.join(root, "config.example.toml"))
        self.assertEqual(s.phones[0].socks_port, 1080)


class RotationTests(unittest.TestCase):
    def setUp(self):
        self.hist = IpHistory(None, 1000)

    def test_fast_path(self):
        ctl = FakeControl(["203.0.113.1", "203.0.113.2"])
        res = rotation.rotate(ctl, ctl.check, self.hist, "203.0.113.1", (0.5, 1.0, 4.0), sleep=no_sleep)
        self.assertTrue(res.ok)
        self.assertEqual((res.new_ip, res.tries), ("203.0.113.2", 1))
        self.assertFalse(ctl.airplane_on)

    def test_repeat_ip_is_skipped(self):
        self.hist.add("203.0.113.2")  # carrier hands out an IP we used before
        ctl = FakeControl(["203.0.113.1", "203.0.113.2", "203.0.113.1", "203.0.113.3"])
        res = rotation.rotate(ctl, ctl.check, self.hist, "203.0.113.1", (0.5, 1.0, 4.0), sleep=no_sleep)
        self.assertTrue(res.ok)
        self.assertEqual((res.new_ip, res.tries), ("203.0.113.3", 3))
        self.assertTrue(self.hist.seen("203.0.113.3"))

    def test_gives_up_and_never_leaves_airplane_on(self):
        ctl = FakeControl(["203.0.113.1"] * 10)
        res = rotation.rotate(ctl, ctl.check, self.hist, "203.0.113.1", (0.5, 1.0), sleep=no_sleep)
        self.assertFalse(res.ok)
        self.assertIn("repeat", res.reason)
        self.assertFalse(ctl.airplane_on)


class HistoryTests(unittest.TestCase):
    def test_persist_and_window(self):
        with tempfile.TemporaryDirectory() as d:
            path = os.path.join(d, "h.json")
            h = IpHistory(path, 3)
            for ip in ("a", "b", "c", "d"):
                h.add(ip)
            self.assertFalse(h.seen("a"))
            h2 = IpHistory(path, 3)
            self.assertTrue(h2.seen("d") and h2.seen("b"))
            self.assertEqual(len(h2), 3)


class BatteryTests(unittest.TestCase):
    def test_band(self):
        self.assertTrue(battery.decide(50, 30, 50, 60))
        self.assertFalse(battery.decide(60, 30, 50, 60))
        self.assertIsNone(battery.decide(55, 30, 50, 60))
        self.assertFalse(battery.decide(40, 45, 50, 60))   # too hot: no charging
        self.assertTrue(battery.decide(10, 45, 50, 60))    # safety floor beats heat
        self.assertIsNone(battery.decide(None, 30, 50, 60))


class DnsTests(unittest.TestCase):
    def test_roundtrip(self):
        q = dns.build_query("example.com", 0x1234)
        # answer: header + question + one A record using a compression pointer to the question name
        header = bytes.fromhex("1234 8180 0001 0001 0000 0000".replace(" ", ""))
        question = q[12:]
        answer = bytes.fromhex("c00c 0001 0001 0000003c 0004 5db8d822".replace(" ", ""))
        addrs, ttl = dns.parse_response(header + question + answer, 0x1234)
        self.assertEqual(addrs, ["93.184.216.34"])
        self.assertEqual(ttl, 60)
        with self.assertRaises(ValueError):
            dns.parse_response(header + question + answer, 0x9999)


class TraceTests(unittest.TestCase):
    def test_parse(self):
        self.assertEqual(ipcheck.parse_trace("fl=1\nip=198.51.100.7\nts=1"), "198.51.100.7")
        self.assertIsNone(ipcheck.parse_trace("nothing"))


if __name__ == "__main__":
    unittest.main()
