"""Read a phone's public IP fast: ask two Cloudflare trace servers at once, take the first answer."""
from __future__ import annotations

import socket
import ssl
from concurrent.futures import FIRST_COMPLETED, ThreadPoolExecutor, wait

TRACE_HOSTS = ("1.1.1.1", "1.0.0.1")
_POOL = ThreadPoolExecutor(max_workers=8, thread_name_prefix="ipcheck")
_CTX = ssl.create_default_context()


def parse_trace(text: str) -> str | None:
    for line in text.splitlines():
        if line.startswith("ip="):
            return line[3:].strip() or None
    return None


def _trace(factory, host: str, timeout: float) -> str | None:
    sock = factory.socket()
    try:
        sock.settimeout(timeout)
        sock.connect((host, 443))
        with _CTX.wrap_socket(sock, server_hostname=host) as tls:
            tls.sendall(f"GET /cdn-cgi/trace HTTP/1.1\r\nHost: {host}\r\nConnection: close\r\n\r\n".encode())
            data = b""
            while len(data) < 8192:
                chunk = tls.recv(4096)
                if not chunk:
                    break
                data += chunk
        return parse_trace(data.decode(errors="replace"))
    finally:
        sock.close()


def public_ip(factory, timeout: float = 3.0) -> str | None:
    """First answer from either server wins (about 1-2 s faster than asking one after the other)."""
    futures = {_POOL.submit(_trace, factory, host, timeout) for host in TRACE_HOSTS}
    while futures:
        done, futures = wait(futures, timeout=timeout + 1, return_when=FIRST_COMPLETED)
        if not done:
            return None
        for fut in done:
            try:
                ip = fut.result()
            except (OSError, ssl.SSLError):
                ip = None
            if ip:
                return ip
    return None
