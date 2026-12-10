#!/system/bin/sh
# mobile-proxy-farm phone guard (optional, rooted phones with Magisk or KernelSU).
# Install: adb push mpf-guard.sh /data/local/tmp/ && adb shell su -c 'cp /data/local/tmp/mpf-guard.sh
#          /data/adb/service.d/ && chmod 755 /data/adb/service.d/mpf-guard.sh'  (then reboot)
#
# What it does, every 30 s, on the phone itself (works even when the PC's ADB is stuck):
#   1. USB cable connected but tethering off  -> turn USB tethering back on
#   2. still off after 2 tries                -> USB soft reconnect (the PC sees a short re-plug)
#   3. nothing helps for 15 min               -> reboot (max once per hour; set MAX_REBOOTS=0 to disable)
# It never touches mobile data, airplane mode, the screen or charging.

FUNCTION=${FUNCTION:-rndis}          # rndis or ncm: must match usb_function in config.toml
MAX_REBOOTS=${MAX_REBOOTS:-1}        # per hour
DIR=/data/adb/mpf-guard
LOG=/data/local/tmp/mpf-guard.log
mkdir -p $DIR

[ "$1" = "loop" ] || { nohup sh "$0" loop >/dev/null 2>&1 & exit 0; }

# Single instance. A PID file alone is not enough: after a reboot the old PID may belong to another
# process, and a plain "kill -0" would then stop the guard from ever starting. Check the command line.
old=$(cat $DIR/pid 2>/dev/null)
if [ -n "$old" ] && tr '\0' ' ' < /proc/$old/cmdline 2>/dev/null | grep -q "mpf-guard.sh loop"; then
  exit 0
fi
echo $$ > $DIR/pid

log() {
  printf '[%s] %s\n' "$(date '+%F %T')" "$*" >> "$LOG"
  [ "$(wc -l < $LOG)" -gt 300 ] && { tail -n 200 $LOG > $LOG.tmp; mv $LOG.tmp $LOG; }
}

udc() { ls /sys/class/udc 2>/dev/null | head -n 1; }
cable_in() { [ "$(cat /sys/class/udc/$(udc)/state 2>/dev/null)" = configured ]; }
tethering_on() {
  for i in rndis0 ncm0 usb0; do
    ip -4 addr show $i 2>/dev/null | grep -q "inet " && return 0
  done
  return 1
}

while [ "$(getprop sys.boot_completed)" != 1 ]; do sleep 5; done
sleep 45
log "guard started (function=$FUNCTION)"
tries=0; bad_since=0
while :; do
  now=$(date +%s)
  if ! cable_in; then
    tries=0; bad_since=0                         # no cable: nothing on the phone can fix that
  elif tethering_on; then
    [ $bad_since -gt 0 ] && log "healthy again after $((now - bad_since))s"
    tries=0; bad_since=0
  else
    [ $bad_since -eq 0 ] && { bad_since=$now; log "tethering is off while the cable is in"; }
    tries=$((tries + 1))
    if [ $tries -le 2 ]; then
      log "fix: svc usb setFunctions $FUNCTION (try $tries)"
      svc usb setFunctions $FUNCTION
    elif [ $tries -le 4 ] && [ -n "$(udc)" ]; then
      log "fix: USB soft reconnect"
      echo disconnect > /sys/class/udc/$(udc)/soft_connect; sleep 3
      echo connect > /sys/class/udc/$(udc)/soft_connect; sleep 5
      svc usb setFunctions $FUNCTION
    elif [ $((now - bad_since)) -ge 900 ] && [ "$MAX_REBOOTS" -gt 0 ]; then
      last=$(cat $DIR/last_reboot 2>/dev/null || echo 0)
      if [ $((now - last)) -ge 3600 ]; then
        echo $now > $DIR/last_reboot; log "fix: reboot after $((now - bad_since))s"; sync; reboot
      fi
    fi
  fi
  sleep 30
done
