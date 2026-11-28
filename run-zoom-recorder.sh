#!/usr/bin/env bash
# Record a Zoom webinar unattended, either now (detached from the terminal) or at a set local time.
# Usage: ZOOM_URL='https://...zoom.us/w/...?tk=...' ./run-zoom-recorder.sh [-d DUR] [-w DUR] [-f] [TIME]
#   -d DUR  maximum recording length after joining (default 3h)
#   -w DUR  how long to wait for the host to start (default 1h)
#   -f      run in the foreground instead of detaching (what the systemd timer uses)
#   TIME    start then instead of now, e.g. '2026-12-03 14:55', via a systemd user timer
# The URL comes from the environment so its access token never lands in this file or in git.

set -euo pipefail

usage() { sed -n '3,7s/^# //p' "$0" >&2; exit 2; }
d=3h w=1h fg=0
while getopts d:w:fh opt; do
  case $opt in d) d=$OPTARG ;; w) w=$OPTARG ;; f) fg=1 ;; *) usage ;; esac
done
shift $((OPTIND - 1))
[ $# -le 1 ] || usage
# Same syntax as parseDuration() in zoom-record.js, checked now so a scheduled run can't fail on it later.
dur_re='^([0-9]+(\.[0-9]+)?|([0-9]+h)?([0-9]+m)?([0-9]+s)?)$'
for v in "$d" "$w"; do
  [[ -n $v && $v =~ $dur_re ]] || { echo "invalid duration: $v (e.g. 90m, 1h30m, 3600)" >&2; exit 2; }
done
: "${ZOOM_URL:?set ZOOM_URL to the full Zoom join link}"
self=$(realpath "$0")
cd "$(dirname "$self")"

if [ $# = 1 ]; then
  when=$1
  next=$(systemd-analyze calendar "$when" 2>/dev/null | sed -n 's/^ *Next elapse: //p') || true
  [ -n "$next" ] && [ "$next" != never ] || { echo "not a future date and time: $when" >&2; exit 2; }
  unit=zoom-rec-$(date -d "$next" +%Y%m%d-%H%M)
  # KillMode=mixed: on stop, SIGTERM goes to node only. It then stops ffmpeg before PulseAudio, and ffmpeg
  # gets exactly one signal. The default would signal every process in the unit at once and break the MKV.
  systemd-run --user --quiet --collect --unit="$unit" \
    --on-calendar="$when" --timer-property=AccuracySec=1s \
    --setenv=ZOOM_URL="$ZOOM_URL" --setenv=PATH="$PATH" \
    -p KillMode=mixed -p TimeoutStopSec=120 \
    "$self" -f -d "$d" -w "$w"
  echo "scheduled for $next as $unit (record up to $d, wait up to $w for the host)"
  echo "  list:   systemctl --user list-timers 'zoom-rec-*'"
  echo "  cancel: systemctl --user stop $unit.timer"
  echo "  stop a running recording: systemctl --user stop $unit.service"
  exit 0
fi

mkdir -p ~/recordings
name=webinar-$(date +%F_%H%M)
rec=(node zoom-record.js -u "$ZOOM_URL" -d "$d" -w "$w" -o ~/recordings/"$name".mkv)
echo "started; log: ~/recordings/${name}_logs/recorder.log"
if [ $fg = 1 ]; then
  exec "${rec[@]}" > ~/recordings/"$name".out 2>&1 < /dev/null
fi
setsid -f "${rec[@]}" > ~/recordings/"$name".out 2>&1 < /dev/null
