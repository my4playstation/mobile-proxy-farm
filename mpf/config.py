"""Load and validate config.toml."""
from __future__ import annotations

import ipaddress
import re
import tomllib
from dataclasses import dataclass, field
from pathlib import Path

NAME_RE = re.compile(r"^[a-z0-9][a-z0-9-]{0,14}$")


class ConfigError(ValueError):
    pass


@dataclass
class BatteryHold:
    enabled: bool = False
    low: int = 50          # start charging at or below this %
    high: int = 60         # stop charging at or above this %
    switch_path: str = "/sys/class/power_supply/battery/charging_enabled"
    on_value: str = "1"
    off_value: str = "0"
    max_temp_c: float = 40.0


@dataclass
class Phone:
    name: str
    serial: str
    socks_port: int
    interface: str = ""          # PC-side USB network interface (stable name via udev, e.g. "mpf-pixel")
    netns: str = ""              # isolation: the interface lives in this network namespace
    usb_function: str = "rndis"  # what `svc usb setFunctions` needs to bring tethering back: rndis | ncm
    root: bool = False           # rooted phone: enables stronger fallbacks (settings write, USB re-enable)
    rotate_hold: float = 0.5     # seconds in airplane mode on the first try
    retry_holds: tuple[float, ...] = (1.0, 4.0)
    battery: BatteryHold = field(default_factory=BatteryHold)


@dataclass
class Settings:
    listen: str = "127.0.0.1"
    api_port: int = 7070
    api_key: str = ""
    socks_user: str = ""
    socks_password: str = ""
    state_dir: str = "/var/lib/mobile-proxy-farm"
    ip_history: int = 1000
    dns: tuple[str, ...] = ("1.1.1.1", "8.8.8.8")
    heal: bool = True
    heal_reboot: bool = True
    panel: bool = True
    adb: str = "adb"
    phones: list[Phone] = field(default_factory=list)

    @property
    def loopback_only(self) -> bool:
        return is_loopback(self.listen)


def is_loopback(host: str) -> bool:
    if host == "localhost":
        return True
    try:
        return ipaddress.ip_address(host).is_loopback
    except ValueError:
        return False


def _pick(cls, raw: dict, where: str):
    known = cls.__dataclass_fields__
    unknown = set(raw) - set(known)
    if unknown:
        raise ConfigError(f"{where}: unknown key(s): {', '.join(sorted(unknown))}")
    return {k: (tuple(v) if isinstance(v, list) else v) for k, v in raw.items()}


def parse(data: dict) -> Settings:
    farm = dict(data.get("farm", {}))
    phones_raw = data.get("phone", [])
    settings = Settings(**_pick(Settings, farm, "[farm]"))
    phones = []
    for i, raw in enumerate(phones_raw):
        raw = dict(raw)
        battery = BatteryHold(**_pick(BatteryHold, raw.pop("battery", {}), f"phone #{i + 1} battery"))
        phones.append(Phone(battery=battery, **_pick(Phone, raw, f"phone #{i + 1}")))
    settings.phones = phones
    validate(settings)
    return settings


def load(path: str | Path) -> Settings:
    try:
        with open(path, "rb") as fh:
            return parse(tomllib.load(fh))
    except FileNotFoundError:
        raise ConfigError(f"config file not found: {path}") from None
    except tomllib.TOMLDecodeError as exc:
        raise ConfigError(f"{path}: {exc}") from None


def validate(s: Settings) -> None:
    if not s.phones:
        raise ConfigError("add at least one [[phone]]")
    if not s.loopback_only:
        # Open on the network: refuse to start without credentials (an open proxy gets abused within hours).
        if len(s.api_key) < 16:
            raise ConfigError("listen is not loopback: set api_key (16+ characters)")
        if not s.socks_user or len(s.socks_password) < 8:
            raise ConfigError("listen is not loopback: set socks_user and socks_password (8+ characters)")
    names, ports, serials = set(), {s.api_port}, set()
    for p in s.phones:
        if not NAME_RE.match(p.name):
            raise ConfigError(f"phone name {p.name!r}: use a-z, 0-9 and '-', max 15 chars")
        if p.name in names:
            raise ConfigError(f"duplicate phone name {p.name!r}")
        if p.serial in serials:
            raise ConfigError(f"duplicate serial for {p.name!r}")
        if p.socks_port in ports or not 1 <= p.socks_port <= 65535:
            raise ConfigError(f"{p.name}: socks_port {p.socks_port} is invalid or already used")
        if p.usb_function not in ("rndis", "ncm"):
            raise ConfigError(f"{p.name}: usb_function must be rndis or ncm")
        if p.netns and not p.interface:
            raise ConfigError(f"{p.name}: netns needs interface (the phone's USB network interface)")
        b = p.battery
        if b.enabled and not 5 <= b.low < b.high <= 100:
            raise ConfigError(f"{p.name}: battery needs 5 <= low < high <= 100")
        names.add(p.name)
        ports.add(p.socks_port)
        serials.add(p.serial)
