#!/usr/bin/env bash
# Repeatable F2 smoke for the Xteink X4 Pro QEMU line.
#
# Scope of this command (F2):
#   * clean 16 MB flash and clean SD card (with the real test books when present),
#   * the image boots to the shelf without a panic,
#   * the shelf index is really written to the card,
#   * a final panel frame with a full UI was painted,
#   * the GT911 model accepts injected tap/Home events and the firmware polls it,
#   * the xteink-buttons chardev accepts a key tap.
#
# The plan's F2 gate also wants the app-level touch scenario "open a book, turn
# a page, Home". The layout/hit-testing/gesture layer for that is F3; until it
# lands, the injected touch events below are verified at the GT911 model/driver
# boundary (the [GT911] trace) and the app-level touch scenario remains open.
#
# Usage: tools/qemu/x4pro-smoke.sh [seconds]   (default 30, must be >= 12)
# Env:   X4PRO_SMOKE_OUT (default build/qemu/x4pro-smoke)
#        X4PRO_FW_DIR   (default build/qemu/x4pro/fw, then .pio/build/x4pro)
#
# The script recreates its own output directory on every run.
set -euo pipefail
cd "$(dirname "$0")/../.."

SECONDS_TO_RUN="${1:-30}"
case "$SECONDS_TO_RUN" in
  ''|*[!0-9]*) echo "x4pro-smoke.sh: seconds must be a positive integer" >&2; exit 2 ;;
esac
if [ "$SECONDS_TO_RUN" -lt 12 ]; then
  echo "x4pro-smoke.sh: at least 12 seconds are needed for boot + input" >&2
  exit 2
fi

OUT="${X4PRO_SMOKE_OUT:-build/qemu/x4pro-smoke}"
case "$OUT" in
  /*) ;;
  *) OUT="$PWD/$OUT" ;;
esac
case "$OUT" in
  "$PWD"/build/qemu/*) ;;
  *) echo "x4pro-smoke.sh: refusing to clear an output path outside build/qemu/: $OUT" >&2; exit 2 ;;
esac
if [ "$OUT" = "$PWD/build/qemu" ]; then
  echo "x4pro-smoke.sh: refusing to use build/qemu itself as the smoke output" >&2
  exit 2
fi

if [ -n "${X4PRO_FW_DIR:-}" ]; then
  FW_DIR="$X4PRO_FW_DIR"
elif [ -f build/qemu/x4pro/fw/firmware.bin ]; then
  FW_DIR=build/qemu/x4pro/fw
else
  FW_DIR=.pio/build/x4pro
fi

fail() {
  echo "SMOKE FAIL: $*" >&2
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

echo "X4 Pro smoke: firmware directory $FW_DIR"
echo "clean flash + clean SD, ${SECONDS_TO_RUN}s QEMU run, output $OUT"

# Start the normal boot wrapper in the background and drive its chardev sockets
# while QEMU is alive.
X4PRO_OUT="$OUT" X4PRO_FW_DIR="$FW_DIR" QEMU_FRESH_FLASH=1 QEMU_FRESH_SD=1 \
  tools/qemu/x4pro-boot.sh "$SECONDS_TO_RUN" > "$OUT/boot.out" 2>&1 &
BOOT_PID=$!

deadline=$((SECONDS + 90))
while [ ! -S "$OUT/touch.sock" ]; do
  if ! kill -0 "$BOOT_PID" 2>/dev/null; then
    echo "--- boot.out tail"
    tail -n 30 "$OUT/boot.out" >&2 || true
    fail "boot wrapper exited before opening the touch socket"
  fi
  if [ "$SECONDS" -ge "$deadline" ]; then
    echo "--- boot.out tail"
    tail -n 30 "$OUT/boot.out" >&2 || true
    fail "touch socket did not appear within 90s"
  fi
  sleep 0.2
done

# Let the firmware finish booting, scanning the card and painting the shelf
# before injecting events. The QEMU timeout starts independently.
sleep 8

cat > "$OUT/touch-scenario.txt" <<'EOF'
# model-level touch smoke: a tap on the shelf and the capacitive Home key
tap 240 380 80
sleep 0.2
home-tap 80
EOF

tools/qemu/x4pro-input.py --socket "$OUT/touch.sock" --wait 10 \
  touch script "$OUT/touch-scenario.txt" || fail "touch injection failed"
tools/qemu/x4pro-input.py --socket "$OUT/keys.sock" --wait 10 \
  key tap up || fail "button injection failed"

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
[ "$frames" -ge 3 ] || fail "only $frames panel frames were painted (need Boot + Scanning + Shelf)"

stats=$(.venv/bin/python tools/qemu/x4pro-frame.py --input "$OUT/frame.bin" --stats-only) ||
  fail "could not read the final panel frame"
echo "final frame: $stats"
rows=$(printf '%s\n' "$stats" | grep -oE '[0-9]+/[0-9]+ non-empty rows' | head -n 1 | cut -d/ -f1)
[ -n "$rows" ] && [ "$rows" -ge 400 ] ||
  fail "the final frame looks like a blank/loading screen (${rows:-?}/480 non-empty rows)"

.venv/bin/python tools/qemu/sd-files.py --image "$OUT/sd.img" \
  > "$OUT/card.txt" || fail "could not read the SD image"
grep -q "/.crosspoint/shelf/books.json" "$OUT/card.txt" ||
  fail "the firmware did not write the shelf index to the card"

grep -q "\[GT911\] R" "$OUT/qemu.log" ||
  fail "the image never polled the GT911 (no [GT911] R trace)"
grep -q "\[GT911\] cmd 'tap'" "$OUT/qemu.log" ||
  fail "the GT911 model did not receive the tap"
grep -q "\[GT911\] cmd 'home-tap'" "$OUT/qemu.log" ||
  fail "the GT911 model did not receive the Home tap"

echo "SMOKE OK: frames=$frames, shelf rows=$rows, index on card, GT911 tap/Home accepted"
echo "NOTE: app-level touch hit-testing and the open-book/page-turn/Home scenario are F3;"
echo "      this run verifies the F2 QEMU model and the image's boot/shelf path."
