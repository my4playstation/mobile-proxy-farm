"""IP rotation: a short airplane-mode cycle, then wait for a NEW, never-seen IP.

The carrier hands out a fresh address when the phone re-attaches. The first try uses a very
short hold (0.5 s) because that is usually enough and keeps rotations around 8-12 s; when the
carrier gives back the same or a recently used IP, the next tries hold longer.
"""
from __future__ import annotations

import time
from dataclasses import dataclass, field


@dataclass
class RotationResult:
    ok: bool
    old_ip: str | None
    new_ip: str | None
    seconds: float
    tries: int
    reason: str = ""
    holds: list[float] = field(default_factory=list)

    def as_dict(self) -> dict:
        return {"ok": self.ok, "old_ip": self.old_ip, "new_ip": self.new_ip, "seconds": round(self.seconds, 1),
                "tries": self.tries, "reason": self.reason}


def wait_for_ip(check, timeout: float, poll: float = 0.5, clock=time.monotonic, sleep=time.sleep) -> str | None:
    end = clock() + timeout
    while clock() < end:
        ip = check()
        if ip:
            return ip
        sleep(poll)
    return None


def rotate(control, check, history, old_ip: str | None, holds: tuple[float, ...], wait_timeout: float = 45,
           clock=time.monotonic, sleep=time.sleep) -> RotationResult:
    """control.airplane(bool) -> bool, check() -> ip|None, history.seen(ip)/add(ip)."""
    start = clock()
    used = []
    reason = ""
    for tries, hold in enumerate(holds, 1):
        used.append(hold)
        if not control.airplane(True):
            reason = "could not enable airplane mode"
            control.airplane(False)
            continue
        sleep(hold)
        if not control.airplane(False):
            # The worst outcome is a phone left in airplane mode: try once more before giving up.
            sleep(1)
            if not control.airplane(False):
                return RotationResult(False, old_ip, None, clock() - start, tries, "phone stuck in airplane mode", used)
        new_ip = wait_for_ip(check, wait_timeout, clock=clock, sleep=sleep)
        if not new_ip:
            reason = "no internet after airplane cycle"
            continue
        if new_ip == old_ip or history.seen(new_ip):
            reason = f"carrier gave a repeat IP ({'same' if new_ip == old_ip else 'recently used'})"
            continue
        history.add(new_ip)
        return RotationResult(True, old_ip, new_ip, clock() - start, tries, "", used)
    return RotationResult(False, old_ip, None, clock() - start, len(holds), reason or "no fresh IP", used)
