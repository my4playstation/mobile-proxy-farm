"""Command line: `python -m mpf run|check|rotate|status`."""
from __future__ import annotations

import argparse
import asyncio
import json
import logging
import signal
import sys
import threading
import urllib.request
from concurrent.futures import ThreadPoolExecutor

from . import __version__, api, config
from .adb import Adb
from .farm import PhoneRuntime
from .socks5 import SocksServer

DEFAULT_CONFIG = "/etc/mobile-proxy-farm/config.toml"
log = logging.getLogger("mpf")


class Farm:
    def __init__(self, settings, runtimes=None):
        self.settings = settings
        self.phones = runtimes or {p.name: PhoneRuntime(p, settings) for p in settings.phones}
        self.stop = threading.Event()
        self.socks: list[SocksServer] = []
        self.httpd = None
        self.loop: asyncio.AbstractEventLoop | None = None

    async def _start_socks(self):
        s = self.settings
        for rt in self.phones.values():
            rt.bind_loop(asyncio.get_running_loop())
            server = SocksServer(rt, s.listen, rt.cfg.socks_port, s.socks_user, s.socks_password)
            await server.start()
            self.socks.append(server)

    def start(self):
        """Start everything in background threads (also used by the tests)."""
        self.loop = asyncio.new_event_loop()
        self.loop.set_default_executor(ThreadPoolExecutor(max_workers=128, thread_name_prefix="socks"))
        threading.Thread(target=self.loop.run_forever, daemon=True, name="socks-loop").start()
        asyncio.run_coroutine_threadsafe(self._start_socks(), self.loop).result(10)
        self.httpd = api.serve(self, self.settings.listen, self.settings.api_port)
        threading.Thread(target=self.httpd.serve_forever, daemon=True, name="api").start()
        for rt in self.phones.values():
            threading.Thread(target=rt.run_forever, args=(self.stop,), daemon=True, name=f"heal-{rt.cfg.name}").start()

    def shutdown(self):
        self.stop.set()
        if self.httpd:
            self.httpd.shutdown()
        if self.loop:
            for srv in self.socks:
                if srv.server:
                    self.loop.call_soon_threadsafe(srv.server.close)
            self.loop.call_soon_threadsafe(self.loop.stop)


def cmd_run(args) -> int:
    settings = config.load(args.config)
    farm = Farm(settings)
    farm.start()
    s = settings
    print(f"mobile-proxy-farm {__version__}: {len(farm.phones)} phone(s)")
    for rt in farm.phones.values():
        print(f"  {rt.cfg.name:<15} socks5://{s.listen}:{rt.cfg.socks_port}  ({rt.factory.kind}: "
              f"{rt.cfg.netns or rt.cfg.interface})")
    print(f"  panel + API     http://{s.listen}:{s.api_port}/")
    done = threading.Event()
    for sig in (signal.SIGINT, signal.SIGTERM):
        signal.signal(sig, lambda *_: done.set())
    done.wait()
    farm.shutdown()
    return 0


def cmd_check(args) -> int:
    settings = config.load(args.config)
    print(f"config OK: {len(settings.phones)} phone(s), API on {settings.listen}:{settings.api_port}")
    bad = 0
    for p in settings.phones:
        state = Adb(p.serial, settings.adb).state() or "not connected"
        from .netio import factory_for
        addr = factory_for(p).address()
        ok = state == "device" and addr
        bad += not ok
        print(f"  {'OK ' if ok else 'BAD'} {p.name:<15} adb={state:<13} interface={p.interface or '-'} "
              f"address={addr or 'none'}")
    return 1 if bad else 0


def _api(args, method: str, path: str, body: dict | None = None) -> int:
    settings = config.load(args.config)
    host = "127.0.0.1" if settings.listen in ("0.0.0.0", "::") else settings.listen
    req = urllib.request.Request(f"http://{host}:{settings.api_port}{path}", method=method,
                                 data=json.dumps(body or {}).encode() if method == "POST" else None,
                                 headers={"X-API-Key": settings.api_key, "Content-Type": "application/json"})
    try:
        with urllib.request.urlopen(req, timeout=180) as resp:
            print(json.dumps(json.load(resp), indent=2))
            return 0
    except urllib.error.HTTPError as exc:
        print(exc.read().decode(errors="replace"))
        return 1
    except OSError as exc:
        print(f"farm not reachable: {exc}")
        return 1


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(prog="mpf", description="Mobile Proxy Farm: Android phones as rotating 4G/5G proxies")
    parser.add_argument("--version", action="version", version=__version__)
    parser.add_argument("-c", "--config", default=DEFAULT_CONFIG)
    sub = parser.add_subparsers(dest="cmd", required=True)
    sub.add_parser("run", help="start the farm")
    sub.add_parser("check", help="check the config, ADB and phone interfaces")
    sub.add_parser("status", help="show every phone's status")
    r = sub.add_parser("rotate", help="get a new IP for one phone")
    r.add_argument("phone")
    args = parser.parse_args(argv)
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(message)s", datefmt="%H:%M:%S")
    try:
        if args.cmd == "run":
            return cmd_run(args)
        if args.cmd == "check":
            return cmd_check(args)
        if args.cmd == "status":
            return _api(args, "GET", "/api/phones")
        return _api(args, "POST", f"/api/phones/{args.phone}/rotate", {"by": "cli"})
    except config.ConfigError as exc:
        print(f"config error: {exc}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main())
