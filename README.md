<div align="center">

# 📱 Mobile Proxy Farm

### Turn Android phones into rotating 4G/5G proxies. Self-hosted, free, no monthly fee per phone.

[![License: MIT](https://img.shields.io/badge/License-MIT-green.svg)](LICENSE)
[![Python 3.11+](https://img.shields.io/badge/python-3.11%2B-blue.svg)](https://www.python.org/)
[![Zero dependencies](https://img.shields.io/badge/dependencies-0-brightgreen.svg)](#-install-in-2-minutes)
[![Platform: Linux](https://img.shields.io/badge/platform-Linux-lightgrey.svg)](#-requirements)
[![GitHub stars](https://img.shields.io/github/stars/my4playstation/mobile-proxy-farm?style=social)](https://github.com/my4playstation/mobile-proxy-farm/stargazers)

**Plug phones into one Linux PC → get one SOCKS5 proxy per phone, a fresh mobile IP on demand,
and a self-healing service with a web panel to watch it all.**

[Install](#-install-in-2-minutes) · [Features](#-features) · [API](#-api) · [Phones](docs/SUPPORTED_PHONES.md) · [AI setup](docs/AI_SETUP_PROMPT.md) · [FAQ](#-faq)

<img src="docs/img/panel.png" alt="Mobile Proxy Farm web panel: phones, exit IPs, battery, rotation times, New IP button" width="900">

<sub>Web panel (demo data from simulated phones)</sub>

</div>

---

## 🤔 Why this exists

Mobile (4G/5G) IPs are among the most trusted IPs on the internet: carriers put many real users
behind each one (carrier-grade NAT), so websites rarely block them. Renting them costs **$6–12.50 per phone per
month** on popular services ([iProxy](https://gologin.com/best-proxy-server-services/iproxy/),
[comparison](https://localtonet.com/vs/iproxy-online)), and the best-known open-source app
([Proxidize Android](https://github.com/proxidize/proxidize-android)) is **archived**.

**Mobile Proxy Farm is the missing free piece:** your phones, your SIM cards, your PC, no cloud,
no per-phone fee, no tunnel through someone else's server.

| | **Mobile Proxy Farm** | Paid phone-proxy services | One-phone proxy apps |
|---|:---:|:---:|:---:|
| Price | **Free (MIT)** | ~$6–12.50 / phone / month | Free |
| Many phones from one PC | ✅ | ✅ | ❌ |
| IP rotation API | ✅ | ✅ | ❌ / partly |
| Never repeats a recent IP | ✅ last 1,000 IPs | varies | ❌ |
| Self-healing (tether, data, reboot) | ✅ | varies | ❌ |
| Battery hold for 24/7 phones | ✅ | ❌ | ❌ |
| Per-phone network isolation | ✅ | n/a | ❌ |
| Your traffic stays on your hardware | ✅ | ❌ (their servers) | ✅ |

## ✨ Features

- ⚡ **Fast IP rotation.** A 0.5 s airplane-mode flick, then the new IP is confirmed by racing two
  Cloudflare trace servers. The same method rotates in **about 8–12 s** on the maintainers' own phones.
- 🔁 **Sticky-IP skip.** Carriers love handing back the same IP. The farm remembers the last 1,000 and
  retries with a longer hold until it gets a genuinely new one.
- 🩹 **Self-healing.** Tethering dropped? Turned back on. Internet dead? Airplane re-attach. Still dead
  after 10 min? Phone reboot (rate-limited, no boot loops). An optional **on-phone guard** fixes
  tethering even when ADB is stuck.
- 🔋 **Battery hold.** Phones plugged in 24/7 swell at 100 %. Keep them between 50 and 60 % (rooted phones).
- 🧱 **Real isolation.** Each phone can live in its own Linux network namespace: proxy traffic can
  never fall back to your home line, and the phone can never see your LAN.
- 🚫 **Fail-closed.** Phone down or rotating? New connections wait, then get refused. Never leaked.
- 🔐 **Secure by default.** SOCKS5 username/password + API key. It refuses to open on your network
  without them. DNS is resolved through the phone, so lookups never leak.
- 🔒 **IP lock for jobs.** Lock a phone's IP while your script logs in; rotations wait until you unlock.
- 🖥️ **Web panel.** Every phone at a glance: IP, carrier, battery, rotation times, one-click New IP.
- 📦 **Zero dependencies.** Python standard library only. One service, one config file.

## 🚀 Install in 2 minutes

```bash
git clone https://github.com/my4playstation/mobile-proxy-farm
cd mobile-proxy-farm
sudo sh install.sh
```

Then:

1. On the phone: enable **USB debugging** and **USB tethering**, accept the ADB prompt.
2. `adb devices` → put the serial in `/etc/mobile-proxy-farm/config.toml`.
3. `ip -br link` → put the phone's USB interface in `interface` (or give it a stable name with
   [`contrib/99-mobile-proxy-farm.rules.example`](contrib/99-mobile-proxy-farm.rules.example)).
4. `mpf check` → every phone should say **OK**.
5. `sudo systemctl enable --now mobile-proxy-farm` and open **http://127.0.0.1:7070**.

```bash
curl -x socks5h://proxy:YOUR_PASSWORD@127.0.0.1:1080 https://ifconfig.me   # → your phone's mobile IP
mpf rotate phone1                                                          # → a fresh one
```

> 💡 Rather let an AI do the setup? Paste [docs/AI_SETUP_PROMPT.md](docs/AI_SETUP_PROMPT.md) into Claude Code
> (or any coding agent) on your Linux box.

## 🔌 API

All calls take `X-API-Key: <api_key>` (or `Authorization: Bearer <api_key>`).

| Method | Path | What it does |
|---|---|---|
| GET | `/api/phones` | Status of every phone |
| GET | `/api/phones/{name}` | One phone |
| POST | `/api/phones/{name}/rotate` | New IP → `{"ok":true,"old_ip":…,"new_ip":…,"seconds":8.4}` |
| POST | `/api/phones/{name}/lock` | `{"owner":"my-job","ttl":600}` → `{"token":…}`: IP stays fixed |
| POST | `/api/phones/{name}/unlock` | `{"token":…}` |
| POST | `/api/phones/{name}/reboot` | Reboot the phone |
| GET | `/api/health` | Liveness (no key needed) |

```python
import requests
API, KEY = "http://127.0.0.1:7070", "your-api-key"
r = requests.post(f"{API}/api/phones/phone1/rotate", headers={"X-API-Key": KEY}).json()
print(r["new_ip"], r["seconds"])
```

Full reference: [docs/API.md](docs/API.md).

## 🧱 Isolation (optional, recommended)

```toml
[[phone]]
name = "phone1"
interface = "mpf-phone1"
netns = "mpf-phone1"     # the interface lives in its own network namespace
```

`scripts/mpf-netns.sh up mpf-phone1 mpf-phone1` creates the namespace, moves the phone's interface
in and gets an address. The farm creates every outbound socket **inside** that namespace, so the
phone is the only way out. Re-plugged phones are moved back in automatically.

## 📋 Requirements

- A Linux PC (a mini-PC or an old laptop is enough) with Python **3.11+** (3.12+ for isolation)
- Android phones with a SIM and mobile data, **USB debugging** on
- Root (Magisk/KernelSU) is **optional**: it unlocks battery hold, the on-phone guard and stronger fixes
- A powered USB hub for more than 2–3 phones

See [docs/SUPPORTED_PHONES.md](docs/SUPPORTED_PHONES.md).

## ❓ FAQ

**How is this different from a normal proxy?** The exit IP belongs to a mobile carrier, shared with
many real users, so it's trusted far more than datacenter IPs.

**How many phones?** As many as your USB ports and hub power allow. Each phone is one SOCKS5 port.

**Does it need root?** No. Root adds battery hold, the phone guard and stronger recovery.

**Windows/macOS?** Not yet: it relies on Linux networking (interface binding, namespaces).

**UDP / QUIC / WebRTC?** v0.1 supports SOCKS5 CONNECT (TCP). UDP ASSOCIATE is on the roadmap.

## 🗺️ Roadmap

- [ ] SOCKS5 UDP ASSOCIATE (QUIC/WebRTC)
- [ ] HTTP proxy port alongside SOCKS5
- [ ] Scheduled auto-rotation (every N minutes)
- [ ] Prometheus metrics
- [ ] USB modem (Huawei HiLink) support

## 🤝 Community

Questions, phone reports and ideas: [GitHub Discussions](https://github.com/my4playstation/mobile-proxy-farm/discussions).
Found a phone that works? Add it to [SUPPORTED_PHONES.md](docs/SUPPORTED_PHONES.md); PRs welcome
([CONTRIBUTING.md](CONTRIBUTING.md)).

⭐ **If this saves you a monthly proxy bill, a star helps others find it.**

## ⚖️ Use responsibly

You are responsible for following your carrier's terms and the laws and site rules where you use it.
This project is for legitimate uses such as testing, QA, ad verification, price monitoring and privacy.

## 📄 License

[MIT](LICENSE)
