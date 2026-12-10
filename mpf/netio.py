"""Where a phone's outbound sockets come from.

* DeviceRoute: sockets pinned to the phone's USB interface (SO_BINDTODEVICE).
* Namespace:   sockets created inside the phone's own network namespace (full isolation:
               the host never routes through the phone, the phone can never reach the host's LAN).
* Direct:      plain sockets, for tests only.

A socket keeps the namespace it was created in, so a single helper thread that joined the
phone's namespace can create sockets that the main asyncio loop then uses normally.
"""
from __future__ import annotations

import fcntl
import os
import queue
import socket
import struct
import threading

SIOCGIFADDR = 0x8915


def iface_ipv4(name: str) -> str | None:
    """IPv4 address of an interface in the CURRENT thread's network namespace, or None."""
    if not name:
        return None
    try:
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
            packed = fcntl.ioctl(s.fileno(), SIOCGIFADDR, struct.pack("256s", name.encode()[:15]))
        return socket.inet_ntoa(packed[20:24])
    except OSError:
        return None


class Direct:
    kind = "direct"

    def socket(self, family=socket.AF_INET, type=socket.SOCK_STREAM) -> socket.socket:
        return socket.socket(family, type)

    def address(self) -> str | None:
        return "127.0.0.1"

    def call(self, fn, *args):
        return fn(*args)

    def close(self):
        pass


class DeviceRoute(Direct):
    kind = "device"

    def __init__(self, interface: str):
        self.interface = interface

    def socket(self, family=socket.AF_INET, type=socket.SOCK_STREAM) -> socket.socket:
        if not iface_ipv4(self.interface):
            raise OSError(f"interface {self.interface} is down")  # fail closed: never leak via the home line
        s = socket.socket(family, type)
        try:
            s.setsockopt(socket.SOL_SOCKET, socket.SO_BINDTODEVICE, self.interface.encode())
        except OSError:
            s.close()
            raise
        return s

    def address(self) -> str | None:
        return iface_ipv4(self.interface)


class Namespace(Direct):
    """Runs work inside /run/netns/<name> on a dedicated thread (needs Python 3.12+ and root)."""
    kind = "netns"

    def __init__(self, netns: str, interface: str):
        if not hasattr(os, "setns"):
            raise RuntimeError("netns isolation needs Python 3.12 or newer")
        self.netns = netns
        self.interface = interface
        self._jobs: queue.Queue = queue.Queue()
        self._thread = None
        self._error = None
        self._lock = threading.Lock()

    def _worker(self, ready: threading.Event):
        try:
            fd = os.open(f"/run/netns/{self.netns}", os.O_RDONLY)
            try:
                os.setns(fd, os.CLONE_NEWNET)  # only this thread moves
            finally:
                os.close(fd)
        except OSError as exc:
            self._error = exc
            ready.set()
            return
        ready.set()
        while True:
            job = self._jobs.get()
            if job is None:
                return
            fn, args, box, done = job
            try:
                box["value"] = fn(*args)
            except BaseException as exc:  # handed back to the caller
                box["error"] = exc
            done.set()

    def _ensure(self):
        with self._lock:
            if self._thread and self._thread.is_alive():
                return
            if not os.path.exists(f"/run/netns/{self.netns}"):
                raise OSError(f"network namespace {self.netns} does not exist")
            ready = threading.Event()
            self._error = None
            self._thread = threading.Thread(target=self._worker, args=(ready,), daemon=True,
                                            name=f"netns-{self.netns}")
            self._thread.start()
            ready.wait(5)
            if self._error:
                self._thread = None
                raise OSError(f"cannot enter {self.netns}: {self._error}")

    def call(self, fn, *args):
        self._ensure()
        box, done = {}, threading.Event()
        self._jobs.put((fn, args, box, done))
        if not done.wait(30):
            raise OSError("namespace worker timed out")
        if "error" in box:
            raise box["error"]
        return box["value"]

    def socket(self, family=socket.AF_INET, type=socket.SOCK_STREAM) -> socket.socket:
        def make():
            if not iface_ipv4(self.interface):
                raise OSError(f"interface {self.interface} is down in {self.netns}")
            return socket.socket(family, type)
        return self.call(make)

    def address(self) -> str | None:
        try:
            return self.call(iface_ipv4, self.interface)
        except OSError:
            return None

    def close(self):
        if self._thread:
            self._jobs.put(None)


def factory_for(phone) -> Direct:
    if phone.netns:
        return Namespace(phone.netns, phone.interface)
    if phone.interface:
        return DeviceRoute(phone.interface)
    raise ValueError(f"{phone.name}: set interface (and optionally netns)")
