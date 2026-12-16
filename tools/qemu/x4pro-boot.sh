#!/usr/bin/env bash
# Boot the Xteink X4 Pro (ESP32-S3) image on the QEMU S3 machine.
#
# This is the X4 Pro line, separate from the X3 boot.sh/X3 machine:
#   - firmware: build/qemu/x4pro/fw if present, else .pio/build/x4pro
#   - images/logs/sockets: build/qemu/x4pro (override with X4PRO_OUT)
#   - QEMU: .venv/qemu/src-xtensa-base/build-xtensa/qemu-system-xtensa
#
# Usage: tools/qemu/x4pro-boot.sh [seconds] [extra qemu args...]
#
# Environment:
#   X4PRO_OUT=path           output directory (default build/qemu/x4pro)
#   X4PRO_FW_DIR=path        firmware directory with bootloader.bin, partitions.bin,
#                            firmware.bin (default: <out>/fw, then .pio/build/x4pro)
#   QEMU_FRESH_FLASH=1       rebuild the 16 MB flash image (blank NVS), even if present
#   QEMU_FRESH_SD=1          recreate the SD image and its seed files
#   X4PRO_SD_BOOKS=0         do not copy build/qemu/sd-books/* into a new SD image
#   X4PRO_NO_SD=1            boot with an empty card slot (no SD image/drive)
#   X4PRO_SD_INSERT_MS=N     attach the SD card only after N real ms (hot insert)
#   XTEINK_TOUCH_TRACE=0     silence the [GT911] event trace (default on)
#   XTEINK_X4PRO_PANEL_TRACE=0  silence the panel trace (default on)
#   QEMU_QMP=path            expose a QMP Unix socket at path
#   X4PRO_TOUCH_SOCK / X4PRO_KEYS_SOCK   override the input sockets
#
# While QEMU runs, inject input from another terminal, e.g.:
#   tools/qemu/x4pro-input.py --socket <out>/touch.sock touch tap 240 380
#   tools/qemu/x4pro-input.py --socket <out>/touch.sock touch home
#   tools/qemu/x4pro-input.py --socket <out>/keys.sock key tap up
#
# Coordinates in the examples are GT911 report values, passed through unchanged;
# the firmware decides how they map to its panel. The raw panel frame is rendered
# at the end with tools/qemu/x4pro-frame.py.
set -euo pipefail
cd "$(dirname "$0")/../.."

if [ "${1:-}" = "-h" ] || [ "${1:-}" = "--help" ]; then
  sed -n '2,37p' "$0"
  exit 0
fi

SECONDS_TO_RUN="${1:-20}"
if [ "$#" -gt 0 ]; then
  shift
fi
case "$SECONDS_TO_RUN" in
  ''|*[!0-9]*) echo "x4pro-boot.sh: seconds must be a non-negative integer" >&2; exit 2 ;;
esac

QEMU_BIN="${QEMU_BIN:-.venv/qemu/src-xtensa-base/build-xtensa/qemu-system-xtensa}"
QEMU_LIB="$PWD/.venv/qemu/lib"
OUT="${X4PRO_OUT:-build/qemu/x4pro}"
case "$OUT" in
  /*) ;;
  *) OUT="$PWD/$OUT" ;;
esac

if [ -z "${X4PRO_FW_DIR:-}" ]; then
  if [ -f "$OUT/fw/firmware.bin" ]; then
    FW_DIR="$OUT/fw"
  elif [ -f .pio/build/x4pro/firmware.bin ]; then
    FW_DIR="$PWD/.pio/build/x4pro"
  else
    echo "x4pro-boot.sh: no X4 Pro firmware found." >&2
    echo "  Build it with: .venv/bin/pio run -e x4pro" >&2
    exit 1
  fi
else
  FW_DIR="$X4PRO_FW_DIR"
  case "$FW_DIR" in
    /*) ;;
    *) FW_DIR="$PWD/$FW_DIR" ;;
  esac
fi

for f in bootloader.bin partitions.bin firmware.bin; do
  if [ ! -f "$FW_DIR/$f" ]; then
    echo "x4pro-boot.sh: missing $FW_DIR/$f" >&2
    exit 1
  fi
done
if [ ! -x "$QEMU_BIN" ]; then
  echo "x4pro-boot.sh: QEMU not found or not executable: $QEMU_BIN" >&2
  echo "  See tools/qemu/README.md for the ESP32-S3 QEMU build." >&2
  exit 1
fi

mkdir -p "$OUT"
FLASH="$OUT/flash.bin"
SD_IMG="$OUT/sd.img"
UART_LOG="$OUT/uart.log"
QEMU_LOG="$OUT/qemu.log"
FRAME="$OUT/frame.bin"
TOUCH_SOCK="${X4PRO_TOUCH_SOCK:-$OUT/touch.sock}"
KEYS_SOCK="${X4PRO_KEYS_SOCK:-$OUT/keys.sock}"
NO_SD="${X4PRO_NO_SD:-0}"

cleanup() {
  if [ -n "${TOUCH_SOCK:-}" ]; then rm -f "$TOUCH_SOCK"; fi
  if [ -n "${KEYS_SOCK:-}" ]; then rm -f "$KEYS_SOCK"; fi
}
trap cleanup EXIT

rm -f "$TOUCH_SOCK" "$KEYS_SOCK" "$FRAME"

# Full flash image. The S3 QEMU machine accepts only a 16 MB flash; pad the
# otherwise much smaller application image to the X4 Pro part size.
need_flash=0
if [ ! -f "$FLASH" ] || [ "${QEMU_FRESH_FLASH:-0}" = "1" ]; then
  need_flash=1
elif [ "$(stat -c%s "$FLASH")" -ne 16777216 ]; then
  need_flash=1
elif [ "$FW_DIR/bootloader.bin" -nt "$FLASH" ] || [ "$FW_DIR/partitions.bin" -nt "$FLASH" ] ||
     [ "$FW_DIR/firmware.bin" -nt "$FLASH" ]; then
  need_flash=1
fi
if [ "$need_flash" = "1" ]; then
  echo "Building 16 MB X4 Pro flash image ($FLASH)"
  .venv/bin/esptool.py --chip esp32s3 merge-bin -o "$FLASH" \
    --flash-mode dio --flash-freq 80m --flash-size 16MB --pad-to-size 16MB \
    0x0 "$FW_DIR/bootloader.bin" \
    0x8000 "$FW_DIR/partitions.bin" \
    0xe000 "$HOME/.platformio/packages/framework-arduinoespressif32/tools/partitions/boot_app0.bin" \
    0x10000 "$FW_DIR/firmware.bin" >/dev/null
fi

# SD image. The guest writes its shelf index and caches to this file, so it is
# intentionally persistent unless QEMU_FRESH_SD=1. A clean card is seedable
# with the same real books the X3 smoke uses. X4PRO_NO_SD=1 leaves the slot
# empty instead (the machine option skips creating the SD card object).
if [ "$NO_SD" != "1" ]; then
  if [ ! -f "$SD_IMG" ] || [ "${QEMU_FRESH_SD:-0}" = "1" ]; then
    BOOK_ARGS=()
    if [ "${X4PRO_SD_BOOKS:-1}" = "1" ] && [ -d build/qemu/sd-books ]; then
      for book in build/qemu/sd-books/*; do
        [ -f "$book" ] || continue
        BOOK_ARGS+=(--add "$book:/books/$(basename "$book")")
      done
    fi
    .venv/bin/python tools/qemu/make-sd-image.py --out "$SD_IMG" "${BOOK_ARGS[@]}"
  fi
fi

QMP_ARGS=()
if [ -n "${QEMU_QMP:-}" ]; then
  rm -f "$QEMU_QMP"
  QMP_ARGS=(-qmp "unix:$QEMU_QMP,server=on,wait=off")
fi

echo "X4 Pro QEMU: $QEMU_BIN"
echo "firmware: $FW_DIR"
echo "flash: $FLASH"
if [ "$NO_SD" = "1" ]; then
  echo "SD: (no card)"
else
  echo "SD: $SD_IMG"
fi
echo "touch socket: $TOUCH_SOCK"
echo "keys socket: $KEYS_SOCK"
echo "inject: tools/qemu/x4pro-input.py --socket $TOUCH_SOCK touch tap 240 380"
echo "        tools/qemu/x4pro-input.py --socket $TOUCH_SOCK touch home"
echo "        tools/qemu/x4pro-input.py --socket $KEYS_SOCK key tap up"
echo "Booting for ${SECONDS_TO_RUN}s (machine esp32s3, X4 Pro panel/touch)..."

MACHINE="esp32s3,psram-octal=on,xteink-panel=x4panel,xteink-touch=x4touch"
SD_ARGS=()
if [ "$NO_SD" = "1" ]; then
  MACHINE="$MACHINE,xteink-no-sd=on"
else
  SD_ARGS=(-drive "file=$SD_IMG,if=sd,format=raw")
fi

set +e
timeout "$SECONDS_TO_RUN" env LD_LIBRARY_PATH="$QEMU_LIB" \
  XTEINK_TOUCH_TRACE="${XTEINK_TOUCH_TRACE:-1}" \
  XTEINK_X4PRO_PANEL_TRACE="${XTEINK_X4PRO_PANEL_TRACE:-1}" \
  XTEINK_SD_INSERT_MS="${X4PRO_SD_INSERT_MS:-}" \
  "$QEMU_BIN" \
  -machine "$MACHINE" \
  -m 8M -display none -monitor none \
  -serial "file:$UART_LOG" \
  -chardev "file,id=x4panel,path=$FRAME" \
  -chardev "socket,id=x4touch,path=$TOUCH_SOCK,server=on,wait=off" \
  -chardev "socket,id=x4keys,path=$KEYS_SOCK,server=on,wait=off" \
  -device "xteink-buttons,chardev=x4keys,up-gpio=0,down-gpio=7,power-gpio=3" \
  -drive "file=$FLASH,if=mtd,format=raw" \
  "${SD_ARGS[@]}" \
  "${QMP_ARGS[@]}" "$@" > "$QEMU_LOG" 2>&1
status=$?
set -e

echo "qemu exit=$status (124 is the expected timeout cut)"
echo "--- panic check (uart.log)"
if grep -m 1 -E "assert failed|Guru Meditation|Interrupt wdt|panic" "$UART_LOG"; then
  echo "PANIC DETECTED (see $UART_LOG)"
else
  echo "no panic in the captured window"
fi
echo "--- panel frames"
if [ -s "$FRAME" ]; then
  .venv/bin/python tools/qemu/x4pro-frame.py --input "$FRAME" --list || true
  .venv/bin/python tools/qemu/x4pro-frame.py --input "$FRAME" --out "$OUT/last-frame.png" || true
else
  echo "(no frame was dumped: no SSD1677 MASTER_ACTIVATION reached the model)"
fi
echo "--- touch events accepted by the model"
grep -E '\[GT911\]' "$QEMU_LOG" | tail -n 5 || echo "(no [GT911] trace; XTEINK_TOUCH_TRACE=0?)"
echo "--- SD contents"
if [ "$NO_SD" = "1" ]; then
  echo "(no card inserted)"
else
  .venv/bin/python tools/qemu/sd-files.py --image "$SD_IMG" | head -n 14 || true
fi
echo "logs: $QEMU_LOG (QEMU), $UART_LOG (guest UART), $FRAME (panel)"
echo "help: tools/qemu/README.md, section X4 Pro"

if [ "$status" -ne 0 ] && [ "$status" -ne 124 ]; then
  exit "$status"
fi
