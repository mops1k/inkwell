#!/usr/bin/env bash
# No-SD smoke for the Xteink X3 QEMU line.
#
# Boots the image with an empty microSD slot (machine option xteink-no-sd=on,
# no -drive if=sd) on a clean flash and verifies:
#   * boot reaches the shelf instead of stopping on an SD error screen,
#   * the shelf paints its "SD card not found" empty state,
#   * Confirm/Refresh on the empty page retries the mount, fails cleanly and
#     keeps the UI alive without panic/WDT/reboot.
#
# Usage: tools/qemu/nosd-smoke.sh [firmware.bin]
# Env:   NOSD_SMOKE_OUT (default build/qemu/nosd-smoke)
set -euo pipefail
cd "$(dirname "$0")/../.."

FW_ARG="${1:-}"
FW_ARG="$FW_ARG" NOSD_OUT="${NOSD_SMOKE_OUT:-build/qemu/nosd-smoke}" exec .venv/bin/python - <<'PY'
import hashlib
import os
import subprocess
import sys
import time
from pathlib import Path

sys.path.insert(0, "tools/qemu")
import x3emu

OUT = (Path(os.environ["NOSD_OUT"]) if os.environ.get("NOSD_OUT") else x3emu.ROOT / "build/qemu/nosd-smoke")
if not OUT.is_absolute():
    OUT = x3emu.ROOT / OUT
FW_ARG = os.environ.get("FW_ARG", "")


def fail(reason: str) -> None:
    print(f"NO-SD SMOKE FAIL: {reason}", file=sys.stderr)
    sys.exit(1)


if FW_ARG:
    try:
        firmware = x3emu.install_firmware(Path(FW_ARG))
    except x3emu.EmulatorError as exc:
        print(f"NO-SD SMOKE FAIL: firmware: {exc}", file=sys.stderr)
        sys.exit(1)
else:
    firmware = x3emu.ROOT / "build/qemu/fw/firmware.bin"
    if not firmware.is_file():
        alt = x3emu.ROOT / ".pio/build/default/firmware.bin"
        if alt.is_file():
            try:
                firmware = x3emu.install_firmware(alt)
            except x3emu.EmulatorError as exc:
                print(f"NO-SD SMOKE FAIL: firmware: {exc}", file=sys.stderr)
                sys.exit(1)
        else:
            print("NO-SD SMOKE FAIL: no firmware.bin (build with pio run -e default)", file=sys.stderr)
            sys.exit(1)

OUT.mkdir(parents=True, exist_ok=True)
for stale in OUT.glob("frame-*.png"):
    stale.unlink()

print(f"X3 no-SD smoke: {firmware.relative_to(x3emu.ROOT)} "
      f"md5={hashlib.md5(firmware.read_bytes()).hexdigest()[:12]}, clean flash, empty card slot",
      flush=True)
emu = x3emu.Emulator(firmware=firmware, work_dir=OUT, fresh_flash=True, no_sd=True)
emu.start()
try:
    # Boot splash + shelf empty state.
    try:
        emu.wait_frames(2, timeout=90)
    except x3emu.EmulatorError as exc:
        fail(str(exc))
    emu.wait_idle(0.6, timeout=60)
    frame = emu.frames.frames[-1]
    stats = emu.frame_stats(frame)
    if stats["black"] < 200:
        fail(f"empty shelf not drawn (only {stats['black']} dark pixels, "
                    f"{len(emu.frames.frames)} frame(s))")
    emu.frame_png(frame, OUT / "frame-nosd.png")
    print(f"  empty shelf: frames={len(emu.frames.frames)} dark={stats['black']} "
          f"-> frame-nosd.png", flush=True)

    # Refresh without a card: Confirm runs the empty action, which calls
    # Storage.remount(); the retry fails cleanly and the shelf stays alive.
    # On the emulated C3 the four retry/probe passes take ~10 s, so give the
    # failed remount time to finish before checking the process and the log.
    frames_before = len(emu.frames.frames)
    emu.tap("confirm", 90)
    time.sleep(14.0)
    emu.poll_frames()
    if not emu.running:
        fail("QEMU exited after Refresh without a card")
    uart = emu.uart_text()
    panic_lines = [line for line in uart.splitlines()
                   if "Guru Meditation" in line or "Interrupt wdt" in line
                   or "assert failed" in line or "Task watchdog" in line]
    if panic_lines:
        fail(f"panic/WDT in uart.log: {panic_lines[0]}")
    if emu.sd.exists():
        fail("the no-SD run created an SD image; the slot was not empty")
    # The QEMU C3 board models the cold-boot auto-sleep as one DSLEEP reset
    # (patch 0026), so POWERON + DSLEEP is the normal boot sequence; any other
    # reset cause (WDT, panic, software loop) is a failure.
    resets = [line for line in uart.splitlines() if line.startswith("rst:")]
    if any("DSLEEP" not in line and "POWERON" not in line for line in resets):
        fail(f"unexpected reset without a card: {resets}")
    if len(resets) > 2:
        fail(f"device reset {len(resets)} times without a card: {resets}")
    reboots = len(resets) - 1
    print(f"  after Refresh: frames={len(emu.frames.frames)} (were {frames_before}), "
          f"uart={len(uart)} bytes, reboots={reboots}", flush=True)

    (OUT / "uart.log").write_text(uart)
    (OUT / "boot.log").write_text(emu.qemu_text())
    emu.stop()
finally:
    if emu.running:
        emu.stop()

# Second scenario: a card is inserted 18 s after boot (after the no-card boot
# and its failed mount retries finished), then Refresh picks it up and rebuilds
# the shelf without rebooting the device. The card holds only the lightweight
# seeded /books/test.txt so the scan finishes within the smoke window.
insert_out = OUT / "insert"
insert_out.mkdir(parents=True, exist_ok=True)
insert_image = insert_out / "sd.img"
subprocess.run([sys.executable or "python3", str(x3emu.ROOT / "tools/qemu/make-sd-image.py"),
                "--out", str(insert_image)], cwd=x3emu.ROOT, check=True,
               stdout=subprocess.DEVNULL)
insert_ms = 18000
print(f"X3 no-SD insert scenario: card attached after {insert_ms // 1000} s", flush=True)
insert = x3emu.Emulator(firmware=firmware, work_dir=insert_out, fresh_flash=True,
                        sd_image=insert_image, fresh_sd=False,
                        sd_insert_ms=insert_ms)
insert.start()
try:
    try:
        insert.wait_frames(2, timeout=90)
    except x3emu.EmulatorError as exc:
        fail(f"insert run: {exc}")
    insert.wait_idle(0.6, timeout=60)
    before_count = len(insert.frames.frames)
    before_sig = hashlib.md5(insert.frames.frames[-1].plane(1)).hexdigest()[:8]
    wait_until = insert_ms / 1000.0 + 1.5
    if insert.uptime() < wait_until:
        time.sleep(wait_until - insert.uptime())
    insert.tap("confirm", 90)
    frame = None
    deadline = time.monotonic() + 20
    while time.monotonic() < deadline and insert.running:
        insert.poll_frames()
        for candidate in insert.frames.frames[before_count:]:
            if hashlib.md5(candidate.plane(1)).hexdigest()[:8] != before_sig:
                frame = candidate
                break
        if frame is not None:
            break
        time.sleep(0.05)
    if frame is None:
        fail("insert run: no new frame after Refresh")
    insert.wait_idle(0.6, timeout=60)
    # Wait for the rescan to commit the index to the inserted card.
    index_path = "/.crosspoint/shelf/books.json"
    card_paths: set[str] = set()
    index_deadline = time.monotonic() + 45
    while time.monotonic() < index_deadline and insert.running:
        insert.poll_frames()
        try:
            card = x3emu.read_card(insert.sd)
            card_paths = set(card["paths"])
            if index_path in card_paths:
                break
        except (OSError, x3emu.sd_files.FatError):
            pass
        time.sleep(1.0)
    uart = insert.uart_text()
    panic_lines = [line for line in uart.splitlines()
                   if "Guru Meditation" in line or "Interrupt wdt" in line
                   or "assert failed" in line or "Task watchdog" in line]
    if panic_lines:
        fail(f"insert run panic/WDT: {panic_lines[0]}")
    if index_path not in card_paths:
        fail("insert run: shelf index was not written to the inserted card")
    final = insert.frames.frames[-1]
    insert.frame_png(final, insert_out / "frame-library.png")
    final_stats = insert.frame_stats(final)
    print(f"  after Refresh with card: frames={len(insert.frames.frames)}, "
          f"dark={final_stats['black']}, index on card", flush=True)
    (insert_out / "uart.log").write_text(uart)
    (insert_out / "boot.log").write_text(insert.qemu_text())
    insert.stop()
finally:
    if insert.running:
        insert.stop()

print("NO-SD SMOKE OK: shelf empty state painted, no panic, no reboot, "
      "refresh survived, inserted card picked up and indexed")
PY
