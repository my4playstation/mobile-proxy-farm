#!/bin/sh
# Put a phone's USB network interface in its own network namespace (full isolation).
#   mpf-netns.sh up   <netns> <interface>   create the namespace, move the interface in, get an address
#   mpf-netns.sh down <netns>               remove the namespace (the interface returns to the host)
#   mpf-netns.sh show <netns>               addresses and routes inside the namespace
# Inside the namespace the phone is the ONLY way out, so proxy traffic can never use the PC's own
# internet line, and the phone can never reach your home network. Needs root.
set -eu

ns=${2:-}
iface=${3:-}
[ -n "$ns" ] || { echo "usage: $0 up|down|show <netns> [interface]" >&2; exit 2; }
run() { ip netns exec "$ns" "$@"; }

dhcp() {
  if command -v dhcpcd >/dev/null 2>&1; then
    run dhcpcd -4 -q -w -t 30 --nohook resolv.conf "$iface"
  elif command -v udhcpc >/dev/null 2>&1; then
    run udhcpc -i "$iface" -n -q -t 10
  elif command -v busybox >/dev/null 2>&1; then
    run busybox udhcpc -i "$iface" -n -q -t 10 -s /usr/share/udhcpc/default.script 2>/dev/null \
      || run busybox udhcpc -i "$iface" -n -q -t 10
  elif command -v dhclient >/dev/null 2>&1; then
    run dhclient -4 -1 -pf "/run/mpf-dhclient-$ns.pid" "$iface"
  else
    echo "no DHCP client found (install dhcpcd or busybox)" >&2; exit 1
  fi
}

case "$1" in
  up)
    [ -n "$iface" ] || { echo "interface missing" >&2; exit 2; }
    ip netns list | grep -qw "$ns" || ip netns add "$ns"
    mkdir -p "/etc/netns/$ns"
    printf 'nameserver 1.1.1.1\nnameserver 8.8.8.8\n' > "/etc/netns/$ns/resolv.conf"
    if [ -e "/sys/class/net/$iface" ]; then
      ip link set "$iface" netns "$ns"
    fi
    run ip link set lo up
    run ip link set "$iface" up
    dhcp
    run ip -4 -brief addr show "$iface"
    ;;
  down)
    ip netns pids "$ns" 2>/dev/null | xargs -r kill 2>/dev/null || true
    ip netns del "$ns"
    ;;
  show)
    run ip -4 -brief addr
    run ip route
    ;;
  *)
    echo "usage: $0 up|down|show <netns> [interface]" >&2; exit 2 ;;
esac
