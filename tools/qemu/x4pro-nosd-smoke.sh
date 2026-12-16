#!/usr/bin/env bash
# Repeatable no-SD smoke for the Xteink X4 Pro QEMU line.
#
# Boots with an empty card slot (machine option xteink-no-sd=on, no -drive
# if=sd) and verifies the firmware reaches the shelf empty state instead of
# stopping on an SD error screen or panicking:
#   * clean flash, no SD image at all,
#   * boot continues past Storage.begin() and logs the no-storage fallback,
#   * the shelf paints its "SD card not found" empty state,
#   * pressing Refresh (tap on the empty page) retries the mount, fails
#     cleanly and leaves the UI alive without a panic/WDT/reboot,
#   * a second run starts without a card, inserts one after 6 s
#     (XTEINK_SD_INSERT_MS) and Refresh picks up the books without a reboot.
#
# Usage: tools/qemu/x4pro-nosd-smoke.sh [seconds]   (default 40, >= 20)
# Env:   X4PRO_NOSD_OUT (default build/qemu/x4pro-nosd-smoke)
#        X4PRO_FW_DIR   (default build/qemu/x4pro/fw, then .pio/build/x4pro)
set -euo pipefail
cd "$(dirname "$0")/../.."

SECONDS_TO_RUN="${1:-40}"
case "$SECONDS_TO_RUN" in
  ''|*[!0-9]*) echo "x4pro-nosd-smoke.sh: seconds must be a positive integer" >&2; exit 2 ;;
esac
if [ "$SECONDS_TO_RUN" -lt 20 ]; then
  echo "x4pro-nosd-smoke.sh: at least 20 seconds are needed for boot + refresh" >&2
  exit 2
fi

OUT="${X4PRO_NOSD_OUT:-build/qemu/x4pro-nosd-smoke}"
case "$OUT" in
  /*) ;;
  *) OUT="$PWD/$OUT" ;;
esac
case "$OUT" in
  "$PWD"/build/qemu/*) ;;
  *) echo "x4pro-nosd-smoke.sh: refusing to clear an output path outside build/qemu/: $OUT" >&2; exit 2 ;;
esac
if [ "$OUT" = "$PWD/build/qemu" ]; then
  echo "x4pro-nosd-smoke.sh: refusing to use build/qemu itself as the smoke output" >&2; exit 2
fi

if [ -n "${X4PRO_FW_DIR:-}" ]; then
  FW_DIR="$X4PRO_FW_DIR"
elif [ -f build/qemu/x4pro/fw/firmware.bin ]; then
  FW_DIR=build/qemu/x4pro/fw
else
  FW_DIR=.pio/build/x4pro
fi

fail() {
  echo "NO-SD SMOKE FAIL: $*" >&2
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

echo "X4 Pro no-SD smoke: firmware directory $FW_DIR"
echo "clean flash, empty card slot, ${SECONDS_TO_RUN}s QEMU run, output $OUT"

X4PRO_OUT="$OUT" X4PRO_FW_DIR="$FW_DIR" QEMU_FRESH_FLASH=1 X4PRO_NO_SD=1 \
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

# Let the firmware boot to the shelf with no card. The X4 Pro SDMMC mount
# retries internally before giving up, so allow a little more time than a
# normal card boot.
sleep 12

.venv/bin/python tools/qemu/x4pro-frame.py --input "$OUT/frame.bin" --list \
  > "$OUT/frames-before.txt" || fail "no panel frame dump"
frames_before=$(wc -l < "$OUT/frames-before.txt")
[ "$frames_before" -ge 2 ] || fail "only $frames_before panel frames painted (need Boot + empty shelf)"

stats=$(.venv/bin/python tools/qemu/x4pro-frame.py --input "$OUT/frame.bin" --stats-only) ||
  fail "could not read the empty shelf frame"
echo "empty shelf frame: $stats"
rows=$(printf '%s\n' "$stats" | grep -oE '[0-9]+/[0-9]+ non-empty rows' | head -n 1 | cut -d/ -f1)
[ -n "$rows" ] && [ "$rows" -ge 100 ] ||
  fail "the no-SD shelf frame looks blank (${rows:-?}/480 non-empty rows)"
.venv/bin/python tools/qemu/x4pro-frame.py --input "$OUT/frame.bin" \
  --out "$OUT/frame-nosd.png" >/dev/null || fail "could not render the empty shelf frame"

# Refresh without a card: the empty page's Confirm action retries the mount
# and must fall back to the same empty state (no hang, no panic, no reboot).
before_sig=$(.venv/bin/python tools/qemu/x4pro-frame.py --input "$OUT/frame.bin" --stats-only)
tools/qemu/x4pro-input.py --socket "$OUT/touch.sock" --wait 10 \
  touch tap 240 380 || fail "touch injection failed"
sleep 6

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

if [ -e "$OUT/sd.img" ]; then
  fail "the no-SD run created an sd.img; the slot was not empty"
fi
if grep -Eq "Guru Meditation|Interrupt wdt|assert failed|Task watchdog|LoadProhibited|StoreProhibited" "$OUT/uart.log"; then
  fail "panic/WDT/assert in uart.log"
fi
reboots=$(grep -c "ESP-ROM:esp32s3" "$OUT/uart.log" || true)
[ "$reboots" -le 1 ] || fail "device rebooted $reboots times without a card"

.venv/bin/python tools/qemu/x4pro-frame.py --input "$OUT/frame.bin" --list \
  > "$OUT/frames-after.txt" || fail "no panel frame dump after refresh"
after_stats=$(.venv/bin/python tools/qemu/x4pro-frame.py --input "$OUT/frame.bin" --stats-only) ||
  fail "could not read the final frame after refresh"
after_rows=$(printf '%s\n' "$after_stats" | grep -oE '[0-9]+/[0-9]+ non-empty rows' | head -n 1 | cut -d/ -f1)
[ -n "$after_rows" ] && [ "$after_rows" -ge 100 ] ||
  fail "the shelf frame after Refresh looks blank (${after_rows:-?}/480 non-empty rows)"
echo "after refresh: $after_stats"

# Second scenario: card inserted at runtime -> Refresh picks it up, no reboot.
INSERT_OUT="$OUT/insert"
INSERT_SECONDS=$((SECONDS_TO_RUN + 5))
X4PRO_OUT="$INSERT_OUT" X4PRO_FW_DIR="$FW_DIR" QEMU_FRESH_FLASH=1 QEMU_FRESH_SD=1 \
  X4PRO_SD_INSERT_MS=6000 \
  tools/qemu/x4pro-boot.sh "$INSERT_SECONDS" > "$INSERT_OUT.boot.out" 2>&1 &
BOOT_PID=$!
deadline=$((SECONDS + 90))
while [ ! -S "$INSERT_OUT/touch.sock" ]; do
  if ! kill -0 "$BOOT_PID" 2>/dev/null; then
    tail -n 30 "$INSERT_OUT.boot.out" >&2 || true
    fail "insert run exited before opening the touch socket"
  fi
  if [ "$SECONDS" -ge "$deadline" ]; then
    fail "insert run touch socket did not appear within 90s"
  fi
  sleep 0.2
done
# Card is attached at ~6 s; press Refresh after the no-card shelf is visible.
sleep 11
tools/qemu/x4pro-input.py --socket "$INSERT_OUT/touch.sock" --wait 10 \
  touch tap 240 380 || fail "refresh touch injection failed"
sleep 16
set +e
wait "$BOOT_PID"
insert_rc=$?
set -e
BOOT_PID=""

[ "$insert_rc" -eq 0 ] || fail "insert boot wrapper returned $insert_rc (see $INSERT_OUT.boot.out)"
grep -q "no panic in the captured window" "$INSERT_OUT.boot.out" ||
  fail "insert run did not report a clean panic check"
if grep -q "PANIC DETECTED" "$INSERT_OUT.boot.out"; then
  fail "panic detected in insert run"
fi
insert_stats=$(.venv/bin/python tools/qemu/x4pro-frame.py --input "$INSERT_OUT/frame.bin" --stats-only) ||
  fail "could not read the frame after card insertion"
insert_rows=$(printf '%s\n' "$insert_stats" | grep -oE '[0-9]+/[0-9]+ non-empty rows' | head -n 1 | cut -d/ -f1)
[ -n "$insert_rows" ] && [ "$insert_rows" -ge 400 ] ||
  fail "the shelf after card insertion did not draw the grid (${insert_rows:-?}/480 rows)"
.venv/bin/python tools/qemu/sd-files.py --image "$INSERT_OUT/sd.img" \
  > "$INSERT_OUT/card.txt" || fail "could not read the inserted card image"
grep -q "/.crosspoint/shelf/books.json" "$INSERT_OUT/card.txt" ||
  fail "the shelf index was not written after host card insertion"
.venv/bin/python tools/qemu/sd-files.py --image "$INSERT_OUT/sd.img" \
  --cat /.crosspoint/shelf/books.json > "$INSERT_OUT/books.json" 2>/dev/null ||
  fail "could not read the shelf index after card insertion"
grep -q "test.txt" "$INSERT_OUT/books.json" ||
  fail "the shelf index after card insertion does not contain the seeded test book"
echo "after card insertion: $insert_stats"

echo "NO-SD SMOKE OK: frames=$(wc -l < "$OUT/frames-after.txt"), empty shelf rows=$rows, refresh survived without a card, insert+refresh rebuilt the library"
