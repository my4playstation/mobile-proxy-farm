"""Remember recent exit IPs so a rotation never hands out a repeat ("sticky" carrier IPs)."""
from __future__ import annotations

import json
import os
import threading
from collections import Counter, deque


class IpHistory:
    def __init__(self, path: str | None, size: int = 1000):
        self.path = path
        self.size = size
        self._ips: deque[str] = deque(maxlen=size)
        self._count: Counter[str] = Counter()
        self._lock = threading.Lock()
        self._load()

    def _load(self):
        if not self.path or not os.path.exists(self.path):
            return
        try:
            with open(self.path) as fh:
                for ip in json.load(fh)[-self.size:]:
                    self._push(ip)
        except (OSError, TypeError, ValueError):
            pass

    def _push(self, ip: str):
        if len(self._ips) == self._ips.maxlen:
            old = self._ips[0]
            self._count[old] -= 1
            if self._count[old] <= 0:
                del self._count[old]
        self._ips.append(ip)
        self._count[ip] += 1

    def seen(self, ip: str) -> bool:
        with self._lock:
            return ip in self._count

    def add(self, ip: str):
        with self._lock:
            self._push(ip)
            if self.path:
                tmp = self.path + ".tmp"
                with open(tmp, "w") as fh:
                    json.dump(list(self._ips), fh)
                os.replace(tmp, self.path)

    def __len__(self):
        return len(self._ips)
