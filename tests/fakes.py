"""A simulated phone, so the whole farm can be tested without hardware."""
from __future__ import annotations

import itertools


class FakeControl:
    """Behaves like PhoneControl. `ips` is the sequence of exit IPs the 'carrier' hands out."""

    def __init__(self, ips, battery=55, temp_c=30.0, airplane_ok=True):
        self._ips = iter(ips)
        self.current = next(self._ips)
        self.airplane_on = False
        self.airplane_ok = airplane_ok
        self.calls = []
        self.battery = battery
        self.temp_c = temp_c
        self.charging_value = None

    def airplane(self, on: bool) -> bool:
        self.calls.append(("airplane", on))
        if not self.airplane_ok and on:
            return False
        if self.airplane_on and not on:
            self.current = next(self._ips, self.current)  # re-attach -> carrier assigns an IP
        self.airplane_on = on
        return True

    def check(self):
        return None if self.airplane_on else self.current

    def tether_on(self):
        self.calls.append(("tether_on",))
        return True

    def info(self):
        return {"battery": self.battery, "temp_c": self.temp_c, "charging": False, "carrier": "TestNet",
                "model": "Simulated"}

    def set_charging(self, path, value):
        self.charging_value = value
        self.calls.append(("charging", value))
        return True

    def reboot(self):
        self.calls.append(("reboot",))
        return True


def counter_ips(prefix="203.0.113."):
    return (f"{prefix}{i}" for i in itertools.count(1))
