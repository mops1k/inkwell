#!/usr/bin/env bash
# F3 frontlight smoke for the Xteink X4 Pro QEMU line.
#
# This drives the real Inkwell frontlight UI and the X4 Pro default double-Power
# action against the running emulator:
#
#   Shelf --top-edge down-swipe--> Frontlight panel --brightness tap--> light ON
#   --upward swipe--> Shelf --double Power--> light OFF + settings saved
#
# The tap at x=400 lands near the right end of the brightness track, so the
# brightness value must move up from its default 60 and the light must turn on.
# The panel is closed with an upward swipe because the X4 Pro QEMU key device
# does not wire physical Back/Confirm. Double Power uses two injected presses
# inside ButtonEventManager's 300 ms window and the board default
# BTN_TOGGLE_FRONTLIGHT.
#
# The script then reads /.crosspoint/settings.json from the card and requires:
#   frontlightBrightness > 60 (the track tap was applied and persisted)
#   frontlightOn == 0         (panel tap turned it ON, double Power turned it OFF)
#   btnDoublePower != 0       (the X4 Pro out-of-box double-Power action survived
#                              the startup NVS load; a fresh NVS must not fall back
#                              to BTN_DEFAULT and swallow the double press)
#
# Coordinate note: the X4 Pro GT911 is mounted portrait and the board profile
# applies swapXY + flipY; combined with the portrait UI rotation of the 800x480
# panel, an injected GT911 (x, y) lands at the same (x, y) in the upright UI.
# The gesture coordinates below are therefore written directly in the logical
# 480x800 portrait frame.
#
# Usage: tools/qemu/x4pro-frontlight-smoke.sh [seconds]   (default 40, at least 35)
# Env:   X4PRO_FRONTLIGHT_OUT (default build/qemu/x4pro-frontlight-smoke)
#        X4PRO_FW_DIR         (default .pio/build/x4pro, then build/qemu/x4pro/fw)
#
# The script recreates its own output directory on every run.
set -euo pipefail
cd "$(dirname "$0")/../.."

SECONDS_TO_RUN="${1:-40}"
case "$SECONDS_TO_RUN" in
  ''|*[!0-9]*) echo "x4pro-frontlight-smoke.sh: seconds must be a positive integer" >&2; exit 2 ;;
esac
if [ "$SECONDS_TO_RUN" -lt 35 ]; then
  echo "x4pro-frontlight-smoke.sh: at least 35 seconds are needed for boot + frontlight scenario" >&2
  exit 2
fi

OUT="${X4PRO_FRONTLIGHT_OUT:-build/qemu/x4pro-frontlight-smoke}"
case "$OUT" in
  /*) ;;
  *) OUT="$PWD/$OUT" ;;
esac
case "$OUT" in
  "$PWD"/build/qemu/*) ;;
  *) echo "x4pro-frontlight-smoke.sh: refusing to clear an output path outside build/qemu/: $OUT" >&2; exit 2 ;;
esac
if [ "$OUT" = "$PWD/build/qemu" ]; then
  echo "x4pro-frontlight-smoke.sh: refusing to use build/qemu itself as the smoke output" >&2
  exit 2
fi

# The F3 gate must exercise the newest image, not a stable snapshot that may be
# older than .pio/build/x4pro. Override X4PRO_FW_DIR to test another tree.
if [ -n "${X4PRO_FW_DIR:-}" ]; then
  FW_DIR="$X4PRO_FW_DIR"
elif [ -f .pio/build/x4pro/firmware.bin ]; then
  FW_DIR=.pio/build/x4pro
elif [ -f build/qemu/x4pro/fw/firmware.bin ]; then
  FW_DIR=build/qemu/x4pro/fw
else
  echo "x4pro-frontlight-smoke.sh: no X4 Pro firmware found; build it with .venv/bin/pio run -e x4pro" >&2
  exit 2
fi

fail() {
  echo "FRONTLIGHT SMOKE FAIL: $*" >&2
  exit 1
}

BOOT_PID=""
cleanup() {
  if [ -n "$BOOT_PID" ] && kill -0 "$BOOT_PID" 2>/dev/null; then
    kill "$BOOT_PID" 2>/dev/null || true
    wait "$BOOT_PID" 2>/dev/null || true
  fi
}
trap cleanup EXIT

rm -rf "$OUT"
mkdir -p "$OUT"

echo "X4 Pro frontlight smoke: firmware directory $FW_DIR"
echo "clean flash + default test book, ${SECONDS_TO_RUN}s QEMU run, output $OUT"

.venv/bin/python tools/qemu/make-sd-image.py --out "$OUT/sd.img" > "$OUT/sd-seed.log" ||
  fail "could not seed the SD image"

X4PRO_OUT="$OUT" X4PRO_FW_DIR="$FW_DIR" QEMU_FRESH_FLASH=1 QEMU_FRESH_SD=0 \
  tools/qemu/x4pro-boot.sh "$SECONDS_TO_RUN" > "$OUT/boot.out" 2>&1 &
BOOT_PID=$!

deadline=$((SECONDS + 90))
while [ ! -S "$OUT/touch.sock" ] || [ ! -S "$OUT/keys.sock" ]; do
  if ! kill -0 "$BOOT_PID" 2>/dev/null; then
    tail -n 30 "$OUT/boot.out" >&2 || true
    fail "boot wrapper exited before opening the input sockets"
  fi
  if [ "$SECONDS" -ge "$deadline" ]; then
    tail -n 30 "$OUT/boot.out" >&2 || true
    fail "touch/keys sockets did not appear within 90s"
  fi
  sleep 0.2
done

inject_touch() {
  tools/qemu/x4pro-input.py --socket "$OUT/touch.sock" --wait 10 touch "$@" ||
    fail "touch injection failed: $*"
}

inject_key() {
  tools/qemu/x4pro-input.py --socket "$OUT/keys.sock" --wait 10 key "$@" ||
    fail "key injection failed: $*"
}

snapshot() {
  local label="$1"
  .venv/bin/python tools/qemu/x4pro-frame.py --input "$OUT/frame.bin" \
    --out "$OUT/stage-$label.png" > "$OUT/stage-$label.stats" 2>> "$OUT/snapshot.log" ||
    fail "could not snapshot stage $label"
}

same_file() {
  [ "$(sha256sum "$1" | cut -d' ' -f1)" = "$(sha256sum "$2" | cut -d' ' -f1)" ]
}

# Give the fresh image time to scan the card and paint the shelf.
sleep 12
snapshot shelf

# Top-edge down-swipe opens the frontlight panel on the shelf.
inject_touch swipe 240 30 240 300 --steps 8 --delay-ms 15 --hold-ms 30
sleep 3
snapshot frontlight-panel

# Tap near the right end of the brightness track. This changes brightness and
# turns the light on. Physical up/down keys are the fallback but not wired on
# this QEMU board.
inject_touch tap 400 268
sleep 2
snapshot frontlight-on

# Up-swipe closes the panel back to the shelf. The panel's onExit saves dirty
# frontlight settings before the shelf is shown again.
inject_touch swipe 240 300 240 30 --steps 8 --delay-ms 15 --hold-ms 30
sleep 4
snapshot shelf-return

# Two short Power presses inside the double-click window must run the X4 Pro
# default BTN_TOGGLE_FRONTLIGHT action. The light was just turned ON, so this
# must turn it OFF again.
inject_key double power --ms 80 --gap-ms 60
sleep 3
snapshot shelf-after-power

set +e
wait "$BOOT_PID"
boot_rc=$?
set -e
BOOT_PID=""

[ "$boot_rc" -eq 0 ] || fail "boot wrapper returned $boot_rc (see $OUT/boot.out)"
grep -q "no panic in the captured window" "$OUT/boot.out" ||
  fail "boot.out did not report a clean panic check"
if grep -q "PANIC DETECTED" "$OUT/boot.out"; then
  fail "panic detected by the boot wrapper"
fi

.venv/bin/python tools/qemu/x4pro-frame.py --input "$OUT/frame.bin" --list \
  > "$OUT/frames.txt" || fail "no panel frame dump"
frames=$(wc -l < "$OUT/frames.txt")
[ "$frames" -ge 4 ] || fail "only $frames panel frames were painted (need boot + panel stages)"

for label in shelf frontlight-panel frontlight-on shelf-return shelf-after-power; do
  [ -s "$OUT/stage-$label.png" ] || fail "missing stage snapshot: $label"
done

same_file "$OUT/stage-shelf.png" "$OUT/stage-frontlight-panel.png" &&
  fail "top-edge swipe on the shelf did not open the frontlight panel"
same_file "$OUT/stage-frontlight-panel.png" "$OUT/stage-frontlight-on.png" &&
  fail "brightness track tap did not change the panel"
same_file "$OUT/stage-frontlight-on.png" "$OUT/stage-shelf-return.png" &&
  fail "upward swipe did not close the frontlight panel"
# The settings file is only expected after a frontlight change: the panel marks
# itself dirty and the double-Power action saves the toggled state.
.venv/bin/python tools/qemu/sd-files.py --image "$OUT/sd.img" \
  --cat /.crosspoint/settings.json > "$OUT/settings.json" 2> "$OUT/settings-read.log" ||
  fail "no /.crosspoint/settings.json on the card (frontlight state was not persisted)"

if ! .venv/bin/python - "$OUT/settings.json" <<'PY' > "$OUT/frontlight-settings.txt"
import json
import sys

with open(sys.argv[1], "r", encoding="utf-8") as handle:
    data = json.load(handle)

fields = {key: value for key, value in data.items() if key.startswith("frontlight")}
print("frontlight fields:", fields)

on = data.get("frontlightOn")
brightness = data.get("frontlightBrightness")
double_action = data.get("btnDoublePower")
if on not in (0, False):
    raise SystemExit(
        f"frontlightOn is {on!r}; the panel tap turns the light ON and double Power must turn it OFF"
    )
if isinstance(brightness, bool) or not isinstance(brightness, (int, float)):
    raise SystemExit(f"frontlightBrightness is not numeric: {brightness!r}")
if brightness <= 60:
    raise SystemExit(
        f"frontlightBrightness is {brightness!r}; the brightness track tap at x=400 was not persisted"
    )
if double_action in (None, 0):
    raise SystemExit(
        f"btnDoublePower is {double_action!r}; the X4 Pro default double-Power action did not survive the NVS load"
    )
print(f"frontlightOn={on!r} frontlightBrightness={brightness!r} btnDoublePower={double_action!r}")
PY
then
  cat "$OUT/settings.json" >&2 || true
  fail "frontlight settings assertions failed"
fi

echo "stage snapshots:"
for label in shelf frontlight-panel frontlight-on shelf-return shelf-after-power; do
  printf '  %-20s %s\n' "$label" "$(cat "$OUT/stage-$label.stats")"
done
echo "frontlight settings:"
cat "$OUT/frontlight-settings.txt"
echo "FRONTLIGHT SMOKE OK: frames=$frames, shelf->panel->brightness-on->shelf, double-Power saved settings"
