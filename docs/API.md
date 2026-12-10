# 🔌 API reference

Base URL: `http://<listen>:<api_port>` (default `http://127.0.0.1:7070`).
Auth: `X-API-Key: <api_key>` or `Authorization: Bearer <api_key>` on every `/api/*` call except `/api/health`.
Errors return `{"ok": false, "error": "..."}` with 401 (auth), 404 (unknown) or 409 (locked / busy / failed).

## GET /api/phones
```json
{"ok": true, "time": 1765350000, "phones": [{
  "name": "phone1", "ready": true, "ip": "198.51.100.23", "rotating": false, "adb": "device",
  "isolation": "netns", "socks_port": 1080, "connections": 3, "locked": null,
  "rotations": 41, "failures": 1, "median_rotation_s": 8.6,
  "last_rotation": {"ok": true, "old_ip": "198.51.100.9", "new_ip": "198.51.100.23", "seconds": 8.2,
                    "tries": 1, "reason": "", "at": 1765349990, "by": "api"},
  "battery": 56, "temp_c": 31.5, "charging": false, "battery_hold": [50, 60],
  "carrier": "ExampleTel", "model": "Pixel 6", "ip_history": 412, "events": [...]}]}
```

## POST /api/phones/{name}/rotate
Body (all optional): `{"by": "my-script", "token": "<lock token>", "force": false}`.
Waits until the new IP is confirmed (usually 8–15 s, up to about 2 min with retries) and returns the
`last_rotation` object. Open connections through that phone are closed so clients reconnect on the new IP.
Returns 409 while another client holds the lock (unless you pass its `token`, or `force: true`).

## POST /api/phones/{name}/lock
Body: `{"owner": "login-job", "ttl": 600}` (10 s … 3600 s). Returns `{"ok": true, "token": "...", "ttl": 600, "ip": "..."}`.
While locked, rotations without the token get 409, so your job keeps one IP from start to finish.

## POST /api/phones/{name}/unlock
Body: `{"token": "..."}`.

## POST /api/phones/{name}/reboot
Reboots the phone over ADB. The proxy refuses connections until the phone is back.

## GET /api/health
`{"ok": true, "version": "0.1.0", "phones": 3, "auth": true}`. No key needed (for uptime monitors).

## Examples
```bash
KEY=your-api-key
curl -s -H "X-API-Key: $KEY" http://127.0.0.1:7070/api/phones | jq '.phones[] | {name, ip, ready}'
curl -s -X POST -H "X-API-Key: $KEY" http://127.0.0.1:7070/api/phones/phone1/rotate
TOKEN=$(curl -s -X POST -H "X-API-Key: $KEY" -d '{"owner":"job","ttl":300}' \
        http://127.0.0.1:7070/api/phones/phone1/lock | jq -r .token)
```
