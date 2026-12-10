"""Battery hold: keep a 24/7 phone inside a charge band so its battery does not swell.

A phone that sits at 100 % on a charger for months degrades and can swell. Holding it between,
for example, 50 and 60 % costs nothing (the phone still runs from USB power) and keeps it healthy.
Needs root: the charging switch is a kernel file such as
/sys/class/power_supply/battery/charging_enabled (the path differs per phone; see docs).
"""
from __future__ import annotations

SAFETY_FLOOR = 15  # always charge below this, whatever the band says


def decide(level: int | None, temp_c: float | None, low: int, high: int,
           max_temp_c: float = 40.0) -> bool | None:
    """True = charging on, False = off, None = leave as is (inside the band / unknown level)."""
    if level is None:
        return None
    if level <= SAFETY_FLOOR:
        return True
    if temp_c is not None and temp_c >= max_temp_c:
        return False
    if level <= low:
        return True
    if level >= high:
        return False
    return None
