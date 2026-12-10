"""Small ADB wrapper plus the phone actions the farm needs."""
from __future__ import annotations

import shlex
import subprocess
import time


class Adb:
    def __init__(self, serial: str, binary: str = "adb"):
        self.serial = serial
        self.binary = binary

    def run(self, *args: str, timeout: float = 20) -> tuple[int, str]:
        try:
            out = subprocess.run([self.binary, "-s", self.serial, *args], capture_output=True,
                                 text=True, timeout=timeout)
            return out.returncode, (out.stdout + out.stderr).strip()
        except (subprocess.TimeoutExpired, OSError) as exc:
            return 1, f"{type(exc).__name__}: {exc}"

    def shell(self, command: str, root: bool = False, timeout: float = 20) -> tuple[int, str]:
        if root:
            command = "su -c " + shlex.quote(command)
        return self.run("shell", command, timeout=timeout)

    def state(self) -> str:
        """'device', 'unauthorized', 'offline' or '' when the phone is not connected."""
        code, out = self.run("get-state", timeout=8)
        if code == 0:
            return out.splitlines()[-1].strip() if out else ""
        for word in ("unauthorized", "offline"):
            if word in out:
                return word
        return ""


class PhoneControl:
    """Airplane mode, tethering, battery and info for one phone."""

    def __init__(self, adb: Adb, root: bool = False, usb_function: str = "rndis"):
        self.adb = adb
        self.root = root
        self.usb_function = usb_function

    def airplane_state(self) -> str:
        return self.adb.shell("settings get global airplane_mode_on", timeout=10)[1].strip()

    def airplane(self, on: bool) -> bool:
        """Switch airplane mode and confirm it switched (a silent failure = a phone left offline)."""
        want = "1" if on else "0"
        verb = ("disable", "enable")[on]
        for attempt in range(3):
            if attempt < 2 or not self.root:
                self.adb.shell(f"cmd connectivity airplane-mode {verb}", timeout=20)
            else:  # rooted fallback when the framework command is stuck
                self.adb.shell(f"settings put global airplane_mode_on {want}; "
                               f"am broadcast -a android.intent.action.AIRPLANE_MODE --ez state "
                               f"{'true' if on else 'false'}", root=True, timeout=20)
            for _ in range(15):
                if self.airplane_state() == want:
                    return True
                time.sleep(0.2)
        return False

    def tether_on(self) -> bool:
        code, _ = self.adb.shell(f"svc usb setFunctions {self.usb_function}", root=self.root, timeout=25)
        return code == 0

    def info(self) -> dict:
        """Battery, temperature, charging and carrier in one shell call."""
        cmd = ("b=/sys/class/power_supply/battery; echo cap=$(cat $b/capacity); echo temp=$(cat $b/temp); "
               "echo status=$(cat $b/status); echo carrier=$(getprop gsm.operator.alpha); "
               "echo model=$(getprop ro.product.model)")
        code, out = self.adb.shell(cmd, timeout=10)
        info = {}
        if code != 0:
            return info
        for line in out.splitlines():
            key, _, value = line.partition("=")
            info[key.strip()] = value.strip()
        result = {"carrier": info.get("carrier", "").split(",")[0] or None, "model": info.get("model") or None}
        try:
            result["battery"] = int(info["cap"])
        except (KeyError, ValueError):
            result["battery"] = None
        try:
            result["temp_c"] = int(info["temp"]) / 10
        except (KeyError, ValueError):
            result["temp_c"] = None
        result["charging"] = info.get("status") in ("Charging", "Full")
        return result

    def set_charging(self, path: str, value: str) -> bool:
        code, _ = self.adb.shell(f"echo {shlex.quote(value)} > {shlex.quote(path)}", root=True, timeout=10)
        return code == 0

    def reboot(self) -> bool:
        return self.adb.run("reboot", timeout=20)[0] == 0
