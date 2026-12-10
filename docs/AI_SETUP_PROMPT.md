# 🤖 Let an AI agent set up your farm

Paste the prompt below into Claude Code (or another coding agent that can run shell commands) on the
Linux PC your phones are plugged into. It walks through setup step by step and asks before anything risky.

> ⚠️ Rooting a phone can wipe it or, rarely, brick it. The prompt never roots or flashes anything on its own:
> it only explains the steps and waits for you.

---

```text
You are setting up "Mobile Proxy Farm" (https://github.com/my4playstation/mobile-proxy-farm) on this
Linux PC. Android phones are plugged in by USB. Goal: one working SOCKS5 proxy per phone with IP rotation.

Rules:
- Explain each step in one line before running it. Ask me before: installing packages, editing files in /etc,
  enabling services, or anything on the phone beyond reading state.
- Never root, flash, unlock a bootloader or factory-reset a phone. If root is needed for a feature, tell me
  what it adds and stop.
- Never print or paste my api_key or socks_password into the chat; refer to them as "your key".

Steps:
1. Check: Python >= 3.11 (`python3 --version`), adb installed, `adb devices` lists my phones as "device".
   If a phone shows "unauthorized", tell me to accept the prompt on its screen.
2. For each phone: read model and Android version (`adb -s SERIAL shell getprop ro.product.model`,
   `ro.build.version.release`), whether it is rooted (`adb -s SERIAL shell su -c id`), and the USB network
   interface it creates on this PC after I enable USB tethering (`ip -br link`, compare before/after).
   Find out if it uses rndis or ncm (`adb -s SERIAL shell getprop sys.usb.config`, or the interface driver
   from `ethtool -i IFACE`).
3. Clone the repo, run `sudo sh install.sh`, then fill /etc/mobile-proxy-farm/config.toml with one [[phone]]
   block per phone (name, serial, socks_port starting at 1080, interface, usb_function, root).
   Offer the udev rule from contrib/ so interface names survive re-plugging.
4. If a phone is rooted, offer battery hold: list /sys/class/power_supply/battery/, pick the charge switch
   from docs/SUPPORTED_PHONES.md, test it once (turn charging off, read `status`, turn it back on).
5. Run `mpf check` until every phone says OK, then `sudo systemctl enable --now mobile-proxy-farm`.
6. Prove it works for each phone: curl through the proxy to https://ifconfig.me, run `mpf rotate NAME`,
   and confirm the IP changed. Report a table: phone, IP before, IP after, seconds.
7. If something fails, read `journalctl -u mobile-proxy-farm -n 50` and the panel's "Recent events",
   fix the root cause, and re-test.
Finish with a short summary of what is running and how to open the panel.
```
