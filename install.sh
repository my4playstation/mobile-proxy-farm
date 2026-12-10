#!/bin/sh
# Mobile Proxy Farm installer (Debian/Ubuntu, Fedora, Arch).
#   sudo sh install.sh            install or update
#   sudo sh install.sh uninstall  remove the service and program (keeps /etc/mobile-proxy-farm)
set -eu

APP=/opt/mobile-proxy-farm
ETC=/etc/mobile-proxy-farm
UNIT=/etc/systemd/system/mobile-proxy-farm.service
SRC=$(cd "$(dirname "$0")" && pwd)

say() { printf '\033[1;32m==>\033[0m %s\n' "$*"; }
die() { printf '\033[1;31mxx\033[0m %s\n' "$*" >&2; exit 1; }

[ "$(id -u)" = 0 ] || die "run with sudo"

if [ "${1:-}" = uninstall ]; then
  systemctl disable --now mobile-proxy-farm 2>/dev/null || true
  rm -f "$UNIT"; systemctl daemon-reload
  rm -rf "$APP" /usr/local/bin/mpf
  say "removed (config kept in $ETC)"; exit 0
fi

command -v python3 >/dev/null || die "python3 not found"
python3 -c 'import sys; sys.exit(0 if sys.version_info >= (3, 11) else 1)' \
  || die "Python 3.11+ needed (3.12+ for netns isolation)"

if ! command -v adb >/dev/null; then
  say "installing adb"
  if command -v apt-get >/dev/null; then apt-get update -qq && apt-get install -y -qq adb dhcpcd-base || apt-get install -y -qq adb
  elif command -v dnf >/dev/null; then dnf install -y android-tools dhcpcd
  elif command -v pacman >/dev/null; then pacman -S --noconfirm android-tools dhcpcd
  else die "install adb (android platform-tools) yourself, then run this again"; fi
fi

say "installing program to $APP"
mkdir -p "$APP"
cp -r "$SRC/mpf" "$SRC/scripts" "$SRC/phone" "$SRC/contrib" "$APP/"
cp "$SRC/config.example.toml" "$APP/"

if [ ! -f "$ETC/config.toml" ]; then
  say "creating $ETC/config.toml with a random API key and proxy password"
  mkdir -p "$ETC"
  key=$(python3 -c 'import secrets; print(secrets.token_urlsafe(24))')
  pass=$(python3 -c 'import secrets; print(secrets.token_urlsafe(12))')
  sed -e "s|^api_key = \"\"|api_key = \"$key\"|" -e "s|^socks_password = \"\"|socks_password = \"$pass\"|" \
    "$SRC/config.example.toml" > "$ETC/config.toml"
  chmod 600 "$ETC/config.toml"
fi

printf '#!/bin/sh\ncd %s && exec python3 -m mpf "$@"\n' "$APP" > /usr/local/bin/mpf
chmod 755 /usr/local/bin/mpf

cp "$SRC/systemd/mobile-proxy-farm.service" "$UNIT"
systemctl daemon-reload

cat <<EOF

  ✅ Installed. Next steps:
  1. Plug in a phone, enable USB debugging + USB tethering, accept the ADB prompt.
  2. adb devices                          -> copy the serial into $ETC/config.toml
  3. ip -br link                          -> the phone's interface name (or use contrib/*.rules.example)
  4. mpf check                            -> every phone should say OK
  5. systemctl enable --now mobile-proxy-farm
  6. Open http://127.0.0.1:7070  (API key: grep api_key $ETC/config.toml)

EOF
