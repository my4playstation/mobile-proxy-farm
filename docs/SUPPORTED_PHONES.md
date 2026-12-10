# 📱 Supported phones

**Any Android 10+ phone with USB tethering and USB debugging should work** for the basics
(SOCKS5, IP rotation through airplane mode, self-healing over ADB). Root adds battery hold, the
on-phone guard and stronger recovery.

## What each feature needs

| Feature | No root | Root (Magisk / KernelSU) |
|---|:---:|:---:|
| SOCKS5 proxy through the phone | ✅ | ✅ |
| IP rotation (airplane mode) | ✅ Android 10+ | ✅ + fallback when the framework command is stuck |
| Turn tethering back on | ✅ on most phones | ✅ |
| Battery hold (50–60 %) | ❌ | ✅ |
| On-phone guard (`phone/mpf-guard.sh`) | ❌ | ✅ |

## Phones where the methods are proven

The maintainers run the same methods (fast airplane rotation, sticky-IP skip, self-healing, battery hold,
namespace isolation) on these phones in a 24/7 farm. **This first release (v0.1) of the code was tested
with a simulated phone**, so please report your results.

| Phone | Android / ROM | USB function | Root | Notes |
|---|---|---|---|---|
| Xiaomi 11 Lite NE 5G | stock firmware | `ncm` | Magisk | 5G; charging can be paused, but there's no true idle mode |
| Samsung Galaxy A21s | /e/OS | `rndis` | Magisk | `svc usb setFunctions` is killed on this ROM: the phone guard's USB soft reconnect brings tethering back; battery: writing a % to `batt_full_capacity` sets a charge limit |
| Motorola Moto G5S Plus | stock firmware | `rndis` | Magisk | battery: `battery_charging_enabled` (1→0 while USB power stays on) |

## Battery charge switch paths (root)

The path differs per phone. Common ones (check which exists with `adb shell su -c 'ls /sys/class/power_supply/battery/'`):

| Path | on → off |
|---|---|
| `/sys/class/power_supply/battery/charging_enabled` | `1` → `0` |
| `/sys/class/power_supply/battery/battery_charging_enabled` | `1` → `0` |
| `/sys/class/power_supply/battery/input_suspend` | `0` → `1` (reversed!) |

Set `switch_path`, `on_value` and `off_value` in `[phone.battery]`. Watch `charging` in the panel for a
few minutes to confirm the phone really stops charging.

## Add your phone

Open a PR adding a row (model, ROM, `usb_function`, root, what worked) or post it in Discussions.
