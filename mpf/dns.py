"""Tiny DNS client that sends its queries through the phone, so lookups never leak via the PC."""
from __future__ import annotations

import random
import socket
import struct
import threading
import time


def build_query(name: str, qid: int) -> bytes:
    labels = b"".join(len(p).to_bytes(1, "big") + p.encode("idna") for p in name.rstrip(".").split("."))
    return struct.pack(">HHHHHH", qid, 0x0100, 1, 0, 0, 0) + labels + b"\x00" + struct.pack(">HH", 1, 1)


def _skip_name(data: bytes, pos: int) -> int:
    while True:
        length = data[pos]
        if length == 0:
            return pos + 1
        if length & 0xC0 == 0xC0:  # compression pointer
            return pos + 2
        pos += length + 1


def parse_response(data: bytes, qid: int) -> tuple[list[str], int]:
    """A records and the smallest TTL. Raises ValueError on a bad or failed answer."""
    if len(data) < 12:
        raise ValueError("short DNS reply")
    rid, flags, qd, an, _, _ = struct.unpack(">HHHHHH", data[:12])
    if rid != qid:
        raise ValueError("DNS id mismatch")
    if flags & 0x000F:
        raise ValueError(f"DNS error code {flags & 0x000F}")
    pos = 12
    for _ in range(qd):
        pos = _skip_name(data, pos) + 4
    addrs, ttl = [], 3600
    for _ in range(an):
        pos = _skip_name(data, pos)
        rtype, _rclass, rttl, rlen = struct.unpack(">HHIH", data[pos:pos + 10])
        pos += 10
        if rtype == 1 and rlen == 4:
            addrs.append(socket.inet_ntoa(data[pos:pos + 4]))
            ttl = min(ttl, rttl)
        pos += rlen
    return addrs, ttl


class Resolver:
    def __init__(self, factory, servers=("1.1.1.1", "8.8.8.8"), timeout: float = 2.0):
        self.factory = factory
        self.servers = tuple(servers)
        self.timeout = timeout
        self._cache: dict[str, tuple[float, list[str]]] = {}
        self._lock = threading.Lock()

    def resolve(self, name: str) -> list[str]:
        try:
            socket.inet_aton(name)
            return [name]
        except OSError:
            pass
        now = time.monotonic()
        with self._lock:
            hit = self._cache.get(name)
            if hit and hit[0] > now:
                return hit[1]
        last = None
        for server in self.servers:
            qid = random.randrange(65536)
            sock = self.factory.socket(socket.AF_INET, socket.SOCK_DGRAM)
            try:
                sock.settimeout(self.timeout)
                sock.sendto(build_query(name, qid), (server, 53))
                addrs, ttl = parse_response(sock.recv(4096), qid)
                if addrs:
                    with self._lock:
                        self._cache[name] = (now + max(30, min(ttl, 300)), addrs)
                    return addrs
                last = ValueError(f"no A record for {name}")
            except (ValueError, OSError) as exc:
                last = exc
            finally:
                sock.close()
        raise OSError(f"cannot resolve {name}: {last}")
