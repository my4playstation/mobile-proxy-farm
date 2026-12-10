"""One PhoneRuntime per phone: status, rotation, locks, self-healing and battery hold."""
from __future__ import annotations

import logging
import os
import secrets
import statistics
import subprocess
import threading
import time
from collections import deque
from pathlib import Path

from . import battery, rotation
from .adb import Adb, PhoneControl
from .dns import Resolver
from .history import IpHistory
from .ipcheck import public_ip
from .netio import factory_for

log = logging.getLogger("mpf")
NETNS_SCRIPT = Path(__file__).resolve().parent.parent / "scripts" / "mpf-netns.sh"

HEAL_EVERY = 15             # s between health checks
INTERNET_CHECK_EVERY = 30   # s between public-IP checks while healthy
TETHER_RETRY_GAP = 60       # s between "turn USB tethering back on" attempts
REATTACH_AFTER = 60         # s without internet (link up) before an airplane re-attach
REATTACH_GAP = 900          # at most one re-attach per 15 min
REBOOT_AFTER = 600          # s without internet before a phone reboot (if allowed)
REBOOT_GAP = 1800           # at most one reboot per 30 min (no boot loops)
BATTERY_EVERY = 60
MAX_LOCK_TTL = 3600


class PhoneRuntime:
    def __init__(self, phone, settings, control=None, factory=None, check=None):
        self.cfg = phone
        self.settings = settings
        self.adb = Adb(phone.serial, settings.adb)
        self.control = control or PhoneControl(self.adb, phone.root, phone.usb_function)
        self.factory = factory or factory_for(phone)
        self.resolver = Resolver(self.factory, settings.dns)
        self._check = check or (lambda: public_ip(self.factory))
        state_dir = Path(settings.state_dir)
        state_dir.mkdir(parents=True, exist_ok=True)
        self.history = IpHistory(str(state_dir / f"{phone.name}.history.json"), settings.ip_history)
        self.ip: str | None = None
        self.ip_at = 0.0
        self.adb_state = ""
        self.info: dict = {}
        self.ready = threading.Event()
        self.rotating = False
        self._rot_lock = threading.Lock()
        self.lock_token: str | None = None
        self.lock_owner = ""
        self.lock_until = 0.0
        self.rotations = 0
        self.failures = 0
        self.last_rotation: dict | None = None
        self._durations: deque[float] = deque(maxlen=50)
        self.events: deque[dict] = deque(maxlen=30)
        self._conns: set = set()
        self._conns_lock = threading.Lock()
        self._loop = None
        self._bad_since = 0.0
        self._last_tether_try = 0.0
        self._last_reattach = 0.0
        self._last_reboot = 0.0
        self._last_internet_check = 0.0
        self._last_battery = 0.0
        self._charging_set: bool | None = None
        self.started = time.time()

    # ---------- events / connections ----------
    def event(self, kind: str, detail: str = ""):
        self.events.appendleft({"at": int(time.time()), "kind": kind, "detail": detail})
        log.info("%s: %s %s", self.cfg.name, kind, detail)

    def bind_loop(self, loop):
        self._loop = loop

    def track(self, *writers):
        with self._conns_lock:
            self._conns.update(writers)

    def untrack(self, writer):
        with self._conns_lock:
            self._conns.discard(writer)

    def _drop_connections(self):
        """Old connections die with the old IP anyway; closing them makes clients reconnect at once."""
        with self._conns_lock:
            writers, self._conns = list(self._conns), set()
        if self._loop:
            for w in writers:
                self._loop.call_soon_threadsafe(w.close)

    def wait_ready(self, timeout: float) -> bool:
        return self.ready.wait(timeout)

    # ---------- status ----------
    def status(self) -> dict:
        now = time.time()
        locked = self.lock_token is not None and self.lock_until > now
        return {
            "name": self.cfg.name,
            "serial_tail": self.cfg.serial[-4:],
            "ready": self.ready.is_set(),
            "ip": self.ip,
            "rotating": self.rotating,
            "adb": self.adb_state or "absent",
            "interface": self.cfg.interface,
            "isolation": self.factory.kind,
            "socks_port": self.cfg.socks_port,
            "connections": len(self._conns) // 2,
            "locked": {"owner": self.lock_owner, "seconds_left": int(self.lock_until - now)} if locked else None,
            "rotations": self.rotations,
            "failures": self.failures,
            "median_rotation_s": round(statistics.median(self._durations), 1) if self._durations else None,
            "last_rotation": self.last_rotation,
            "battery": self.info.get("battery"),
            "temp_c": self.info.get("temp_c"),
            "charging": self.info.get("charging"),
            "battery_hold": [self.cfg.battery.low, self.cfg.battery.high] if self.cfg.battery.enabled else None,
            "carrier": self.info.get("carrier"),
            "model": self.info.get("model"),
            "ip_history": len(self.history),
            "events": list(self.events)[:10],
        }

    # ---------- locks: keep the IP fixed while a job runs ----------
    def lock(self, owner: str, ttl: int) -> dict:
        now = time.time()
        if self.lock_token and self.lock_until > now:
            return {"ok": False, "error": f"locked by {self.lock_owner}", "seconds_left": int(self.lock_until - now)}
        self.lock_token = secrets.token_urlsafe(12)
        self.lock_owner = owner[:32] or "client"
        self.lock_until = now + max(10, min(int(ttl), MAX_LOCK_TTL))
        return {"ok": True, "token": self.lock_token, "ttl": int(self.lock_until - now), "ip": self.ip}

    def unlock(self, token: str) -> dict:
        if not self.lock_token or not secrets.compare_digest(token or "", self.lock_token):
            return {"ok": False, "error": "wrong or expired token"}
        self.lock_token, self.lock_owner, self.lock_until = None, "", 0.0
        return {"ok": True}

    # ---------- rotation ----------
    def rotate(self, by: str = "api", force: bool = False, token: str = "") -> dict:
        now = time.time()
        if self.lock_token and self.lock_until > now and not force and not (
                token and secrets.compare_digest(token, self.lock_token)):
            return {"ok": False, "error": f"locked by {self.lock_owner}", "seconds_left": int(self.lock_until - now)}
        if not self._rot_lock.acquire(blocking=False):
            return {"ok": False, "error": "rotation already running"}
        try:
            self.rotating = True
            self.ready.clear()
            self._drop_connections()
            old = self.ip or self._check()
            holds = (self.cfg.rotate_hold, *self.cfg.retry_holds)
            res = rotation.rotate(self.control, self._check, self.history, old, holds)
            if res.ok:
                self.ip, self.ip_at = res.new_ip, time.time()
                self.rotations += 1
                self._durations.append(res.seconds)
            else:
                self.failures += 1
                self.ip = self._check()
            self.last_rotation = {**res.as_dict(), "at": int(time.time()), "by": by}
            self.event("rotated" if res.ok else "rotate_failed",
                       f"{res.seconds:.1f}s, {res.tries} tr{'y' if res.tries == 1 else 'ies'}"
                       + ("" if res.ok else f": {res.reason}"))
            return self.last_rotation
        finally:
            self.rotating = False
            if self.ip:
                self.ready.set()
            self._rot_lock.release()

    def reboot(self) -> dict:
        self.event("reboot", "requested")
        self.ready.clear()
        ok = self.control.reboot()
        return {"ok": ok}

    # ---------- self-healing ----------
    def heal_tick(self):
        if self.rotating:
            return
        now = time.time()
        self.adb_state = self.adb.state()
        link = self.factory.address()
        if not link:
            self._mark_bad(now, "phone network interface down")
            self._fix_link(now)
            return
        if now - self._last_internet_check >= INTERNET_CHECK_EVERY or not self.ready.is_set():
            self._last_internet_check = now
            ip = self._check()
            if ip:
                if not self.ready.is_set():
                    self.event("ready", ip if self._bad_since == 0 else f"{ip} after {int(now - self._bad_since)}s")
                if ip != self.ip:
                    self.ip, self.ip_at = ip, now
                self._bad_since = 0.0
                self.ready.set()
                return
            self._mark_bad(now, "no internet through the phone")
            self._fix_internet(now)

    def _mark_bad(self, now: float, why: str):
        if self.ready.is_set() or self._bad_since == 0:
            self.event("down", why)
            self._bad_since = self._bad_since or now
        self.ready.clear()

    def _fix_link(self, now: float):
        if not self.settings.heal:
            return
        if self.cfg.netns and self._iface_in_host():
            # Replugged phones come back in the host namespace: move the interface into its box again.
            self.event("heal", "re-attaching interface to its network namespace")
            subprocess.run(["sh", str(NETNS_SCRIPT), "up", self.cfg.netns, self.cfg.interface],
                           capture_output=True, timeout=60)
            return
        if self.adb_state == "device" and now - self._last_tether_try >= TETHER_RETRY_GAP \
                and now - self._bad_since >= 20:
            self._last_tether_try = now
            self.event("heal", "turning USB tethering back on")
            self.control.tether_on()

    def _iface_in_host(self) -> bool:
        return os.path.exists(f"/sys/class/net/{self.cfg.interface}")

    def _fix_internet(self, now: float):
        if not self.settings.heal or self.adb_state != "device":
            return
        bad_for = now - self._bad_since
        if bad_for >= REATTACH_AFTER and now - self._last_reattach >= REATTACH_GAP:
            self._last_reattach = now
            self.event("heal", "airplane re-attach to the mobile network")
            self.rotate(by="heal", force=True)
        elif self.settings.heal_reboot and bad_for >= REBOOT_AFTER and now - self._last_reboot >= REBOOT_GAP:
            self._last_reboot = now
            self.event("heal", f"rebooting phone after {int(bad_for)}s without internet")
            self.control.reboot()

    # ---------- battery hold ----------
    def battery_tick(self):
        if self.adb_state != "device":
            return
        self.info = self.control.info() or self.info
        b = self.cfg.battery
        if not b.enabled:
            return
        want = battery.decide(self.info.get("battery"), self.info.get("temp_c"), b.low, b.high, b.max_temp_c)
        if want is None or want == self._charging_set:
            return
        if self.control.set_charging(b.switch_path, b.on_value if want else b.off_value):
            self._charging_set = want
            self.event("battery", f"charging {'on' if want else 'off'} at {self.info.get('battery')}%")

    # ---------- loop ----------
    def run_forever(self, stop: threading.Event):
        while not stop.is_set():
            try:
                self.heal_tick()
                if time.time() - self._last_battery >= BATTERY_EVERY:
                    self._last_battery = time.time()
                    self.battery_tick()
            except Exception as exc:  # a watchdog must never die
                log.exception("%s: watchdog error: %s", self.cfg.name, exc)
            stop.wait(HEAL_EVERY)
