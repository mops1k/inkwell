#!/usr/bin/env bash
# F3 app-level touch smoke for the Xteink X4 Pro QEMU line.
#
# Unlike x4pro-smoke.sh (F2 model-level boot/GT911 wiring), this script drives
# the real Inkwell UI with GT911/Home events and a generated multi-page TXT book:
#
#   Shelf --tap--> BookInfo --tap--> Reader --top-swipe--> Frontlight panel
#   --upward swipe--> Reader --right-third tap--> next page --Home tap--> Shelf
#
# The top-swipe deliberately runs while the reader is on screen: it pins the
# F3 decision that the frontlight panel, not the reader menu, owns that gesture
# there. Menu remains reachable by centre tap, long Home and the physical Menu.
#
# Each stage is snapshotted from the running panel stream, so the output
# directory contains immediately reviewable PNGs plus frame statistics.
#
# Coordinate note: the X4 Pro GT911 is mounted portrait and the board profile
# applies swapXY + flipY; combined with the portrait UI rotation of the 800x480
# panel, an injected GT911 (x, y) lands at the same (x, y) in the upright UI.
# The gesture coordinates below are therefore written directly in the logical
# 480x800 portrait frame.
#
# Usage: tools/qemu/x4pro-touch-smoke.sh [seconds]   (default 55, at least 45)
# Env:   X4PRO_TOUCH_OUT (default build/qemu/x4pro-touch-smoke)
#        X4PRO_FW_DIR    (default .pio/build/x4pro, then build/qemu/x4pro/fw)
#
# The script recreates its own output directory on every run.
set -euo pipefail
cd "$(dirname "$0")/../.."

SECONDS_TO_RUN="${1:-55}"
case "$SECONDS_TO_RUN" in
  ''|*[!0-9]*) echo "x4pro-touch-smoke.sh: seconds must be a positive integer" >&2; exit 2 ;;
esac
if [ "$SECONDS_TO_RUN" -lt 45 ]; then
  echo "x4pro-touch-smoke.sh: at least 45 seconds are needed for boot + touch scenario" >&2
  exit 2
fi

OUT="${X4PRO_TOUCH_OUT:-build/qemu/x4pro-touch-smoke}"
case "$OUT" in
  /*) ;;
  *) OUT="$PWD/$OUT" ;;
esac
case "$OUT" in
  "$PWD"/build/qemu/*) ;;
  *) echo "x4pro-touch-smoke.sh: refusing to clear an output path outside build/qemu/: $OUT" >&2; exit 2 ;;
esac
if [ "$OUT" = "$PWD/build/qemu" ]; then
  echo "x4pro-touch-smoke.sh: refusing to use build/qemu itself as the smoke output" >&2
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
  echo "x4pro-touch-smoke.sh: no X4 Pro firmware found; build it with .venv/bin/pio run -e x4pro" >&2
  exit 2
fi

fail() {
  echo "TOUCH SMOKE FAIL: $*" >&2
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

echo "X4 Pro touch smoke: firmware directory $FW_DIR"
echo "clean flash + seeded multi-page book, ${SECONDS_TO_RUN}s QEMU run, output $OUT"

# A book that is guaranteed to span several pages at the X4 Pro default text size.
# Its name sorts before the default test.txt, so it owns the first shelf card.
BOOK="$OUT/A-touch-book.txt"
{
  printf 'Inkwell X4 Pro QEMU touch smoke book.\n\n'
  for chapter in $(seq 1 40); do
    printf 'Chapter %d\n' "$chapter"
    for line in $(seq 1 6); do
      printf 'Sentence %d-%d: the panel, the reader and the page all take this test line. ' "$chapter" "$line"
      printf 'It exists to make a second page and to prove that touch reaches the page stack.\n'
    done
    printf '\n'
  done
} > "$BOOK"

.venv/bin/python tools/qemu/make-sd-image.py --out "$OUT/sd.img" \
  --add "$BOOK:/books/A-touch-book.txt" > "$OUT/sd-seed.log" ||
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
# First card (A-touch-book) at the top-left of the current shelf layout.
inject_touch tap 70 230
sleep 5
snapshot bookinfo
inject_touch tap 240 400
sleep 5
snapshot reader-page1
# Down-swipe from the top 14% of the reader: frontlight panel owns this gesture.
inject_touch swipe 240 30 240 300 --steps 8 --delay-ms 15 --hold-ms 30
sleep 3
snapshot panel-over-reader
sleep 1
# Up-swipe closes the panel without relying on front buttons, which the X4 Pro
# QEMU model does not wire.
inject_touch swipe 240 300 240 30 --steps 8 --delay-ms 15 --hold-ms 30
sleep 4
snapshot reader-after-panel
inject_touch tap 400 400
sleep 4
snapshot reader-page2
inject_touch home-tap --ms 80
sleep 4
snapshot shelf-home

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
[ "$frames" -ge 7 ] || fail "only $frames panel frames were painted (need the whole stage chain)"

for label in shelf bookinfo reader-page1 panel-over-reader reader-after-panel reader-page2 shelf-home; do
  [ -s "$OUT/stage-$label.png" ] || fail "missing stage snapshot: $label"
done

same_file "$OUT/stage-shelf.png" "$OUT/stage-bookinfo.png" &&
  fail "tapping the shelf card did not change the screen"
same_file "$OUT/stage-bookinfo.png" "$OUT/stage-reader-page1.png" &&
  fail "tapping the BookInfo card did not open the reader"
same_file "$OUT/stage-reader-page1.png" "$OUT/stage-panel-over-reader.png" &&
  fail "top swipe over the reader did not open a panel"
same_file "$OUT/stage-panel-over-reader.png" "$OUT/stage-reader-after-panel.png" &&
  fail "upward swipe did not leave the panel"
same_file "$OUT/stage-reader-after-panel.png" "$OUT/stage-reader-page2.png" &&
  fail "right-third tap did not turn the page"
same_file "$OUT/stage-reader-page2.png" "$OUT/stage-shelf-home.png" &&
  fail "Home tap did not return to the shelf"

taps=$(grep -c "\[GT911\] cmd 'tap'" "$OUT/qemu.log" || true)
home_taps=$(grep -c "\[GT911\] cmd 'home-tap'" "$OUT/qemu.log" || true)
[ "$taps" -ge 3 ] || fail "expected at least 3 accepted taps, saw $taps"
[ "$home_taps" -ge 1 ] || fail "Home tap was not accepted by the GT911 model"

echo "stage snapshots:"
for label in shelf bookinfo reader-page1 panel-over-reader reader-after-panel reader-page2 shelf-home; do
  printf '  %-20s %s\n' "$label" "$(cat "$OUT/stage-$label.stats")"
done
echo "TOUCH SMOKE OK: frames=$frames, taps=$taps, home-taps=$home_taps, shelf->book->reader->panel->reader->page2->shelf"
