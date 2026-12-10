"""SOCKS5 server (RFC 1928 CONNECT + RFC 1929 username/password), one per phone.

Every outbound connection is opened through the phone's socket factory, and domain names are
resolved through the phone too. When the phone is down or rotating, new connections wait a
short time and are then refused: traffic never falls back to the PC's own internet line.
"""
from __future__ import annotations

import asyncio
import hmac
import ipaddress
import socket
import struct

REP_OK, REP_FAIL, REP_NOT_ALLOWED, REP_NET_UNREACH, REP_HOST_UNREACH, REP_REFUSED = 0, 1, 2, 3, 4, 5
REP_CMD_UNSUPPORTED, REP_ADDR_UNSUPPORTED = 7, 8
CONNECT_TIMEOUT = 15
RELAY_CHUNK = 65536


def _reply(code: int, bind: tuple[str, int] = ("0.0.0.0", 0)) -> bytes:
    return bytes([5, code, 0, 1]) + socket.inet_aton(bind[0]) + struct.pack(">H", bind[1])


class SocksServer:
    def __init__(self, runtime, host: str, port: int, user: str = "", password: str = ""):
        self.runtime = runtime  # needs: wait_ready(timeout) -> bool, factory, resolver, track(writer)
        self.host = host
        self.port = port
        self.user = user.encode()
        self.password = password.encode()
        self.server: asyncio.base_events.Server | None = None

    async def start(self):
        self.server = await asyncio.start_server(self._handle, self.host, self.port, reuse_address=True)

    async def _auth(self, reader, writer) -> bool:
        ver, nmethods = await reader.readexactly(2)
        if ver != 5:
            return False
        methods = await reader.readexactly(nmethods)
        if self.user:
            if 2 not in methods:
                writer.write(b"\x05\xff")
                return False
            writer.write(b"\x05\x02")
            await writer.drain()
            sub = await reader.readexactly(2)
            user = await reader.readexactly(sub[1])
            plen = (await reader.readexactly(1))[0]
            password = await reader.readexactly(plen)
            ok = hmac.compare_digest(user, self.user) & hmac.compare_digest(password, self.password)
            writer.write(b"\x01\x00" if ok else b"\x01\x01")
            await writer.drain()
            return ok
        if 0 not in methods:
            writer.write(b"\x05\xff")
            return False
        writer.write(b"\x05\x00")
        return True

    async def _target(self, reader) -> tuple[int, str, int]:
        ver, cmd, _rsv, atyp = await reader.readexactly(4)
        if atyp == 1:
            host = socket.inet_ntoa(await reader.readexactly(4))
        elif atyp == 3:
            host = (await reader.readexactly((await reader.readexactly(1))[0])).decode("idna")
        elif atyp == 4:
            host = str(ipaddress.IPv6Address(await reader.readexactly(16)))
        else:
            raise ValueError("bad address type")
        port = struct.unpack(">H", await reader.readexactly(2))[0]
        return cmd, host, port

    async def _open(self, host: str, port: int) -> socket.socket:
        loop = asyncio.get_running_loop()
        rt = self.runtime
        addrs = await loop.run_in_executor(None, rt.resolver.resolve, host)
        last = None
        for addr in addrs[:3]:
            sock = await loop.run_in_executor(None, rt.factory.socket)
            sock.setblocking(False)
            try:
                await asyncio.wait_for(loop.sock_connect(sock, (addr, port)), CONNECT_TIMEOUT)
                return sock
            except (OSError, asyncio.TimeoutError) as exc:
                sock.close()
                last = exc
        raise OSError(f"connect {host}:{port} failed: {last}")

    async def _handle(self, reader: asyncio.StreamReader, writer: asyncio.StreamWriter):
        loop = asyncio.get_running_loop()
        upstream_writer = None
        try:
            if not await asyncio.wait_for(self._auth(reader, writer), 20):
                return
            cmd, host, port = await asyncio.wait_for(self._target(reader), 20)
            if cmd != 1:  # only CONNECT
                writer.write(_reply(REP_CMD_UNSUPPORTED))
                return
            if ":" in host:
                writer.write(_reply(REP_ADDR_UNSUPPORTED))
                return
            if not await loop.run_in_executor(None, self.runtime.wait_ready, 30):
                writer.write(_reply(REP_NET_UNREACH))  # phone down or rotating too long: fail closed
                return
            try:
                sock = await self._open(host, port)
            except OSError:
                writer.write(_reply(REP_HOST_UNREACH))
                return
            local = sock.getsockname()
            writer.write(_reply(REP_OK, (local[0], local[1])))
            await writer.drain()
            up_reader, upstream_writer = await asyncio.open_connection(sock=sock)
            self.runtime.track(writer, upstream_writer)
            await asyncio.gather(self._pipe(reader, upstream_writer), self._pipe(up_reader, writer))
        except (asyncio.IncompleteReadError, asyncio.TimeoutError, ConnectionError, ValueError, OSError):
            pass
        finally:
            for w in (upstream_writer, writer):
                if w is not None:
                    self.runtime.untrack(w)
                    w.close()

    @staticmethod
    async def _pipe(src: asyncio.StreamReader, dst: asyncio.StreamWriter):
        try:
            while data := await src.read(RELAY_CHUNK):
                dst.write(data)
                await dst.drain()
        except (ConnectionError, OSError):
            pass
        finally:
            try:
                dst.write_eof()
            except (OSError, RuntimeError):
                pass
