# Security

- The farm refuses to listen on a non-loopback address without `api_key` and SOCKS5 credentials.
- Never expose port 7070 (API) or the SOCKS ports to the open internet; use a VPN (WireGuard, Tailscale) or SSH tunnel.
- Report vulnerabilities privately through GitHub's "Report a vulnerability" (Security tab), not public issues.
