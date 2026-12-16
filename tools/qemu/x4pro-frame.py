#!/usr/bin/env python3
"""Render Xteink X4 Pro QEMU panel frame dumps into PNGs.

hw/display/xteink_x4pro_panel.c writes one record per SSD1677
MASTER_ACTIVATION to the chardev passed as ``-machine xteink-panel=...``:

    u32 magic 'X4PN' | u32 version | u32 width | u32 height | u32 stride
    u32 planes | u32 flags | u32 index
    then `planes` planes of stride*height bytes:

      plane 0  BW RAM  (0x24)  in a BW pass: 1 = white; in a grayscale pass:
                               the LSB code plane (1 = ink selected)
      plane 1  RED RAM (0x26)  in a BW pass: the old/differential plane; in a
                               grayscale pass: the MSB code plane
      plane 2  screen MSB  } composed picture (version 2): level = 2*MSB + LSB,
      plane 3  screen LSB  } 0 = paper, 1 = light gray, 2 = dark gray, 3 = black

flags bit1 (0x2) marks a 4-level grayscale pass. Rows are already in logical
top-down order (no row flip is needed). The default render is ``screen``: the
picture the panel displays, so anti-aliased reader pages are readable instead
of showing the gray code in RAM. Version-1 dumps without the screen planes fall
back to the BW plane.

Usage:
  tools/qemu/x4pro-frame.py                         # last frame -> frame.png
  tools/qemu/x4pro-frame.py --plane bw --out /tmp/bw.png
  tools/qemu/x4pro-frame.py --plane red --out /tmp/red.png
  tools/qemu/x4pro-frame.py --list                  # metadata for every frame
  tools/qemu/x4pro-frame.py --stats-only
"""

from __future__ import annotations

import argparse
import struct
import sys
import zlib

MAGIC = 0x4E503458  # "X4PN"
HDR_SIZE = 32
DEFAULT_INPUT = "build/qemu/x4pro/frame.bin"
DEFAULT_OUT = "build/qemu/x4pro/frame.png"
PLANES = ("bw", "red")

FLAG_BOTTOM_UP = 0x1
FLAG_GRAY4 = 0x2

PLANE_BW = 0
PLANE_RED = 1
PLANE_SCREEN_MSB = 2
PLANE_SCREEN_LSB = 3

# Screen level (0..3) -> 8-bit intensity: paper, light gray, dark gray, black.
LEVEL_INTENSITY = (255, 170, 85, 0)


class Frame:
    def __init__(self, header: tuple, payload: bytes):
        (magic, version, width, height, stride, planes, flags, index) = header
        self.magic = magic
        self.version = version
        self.width = width
        self.height = height
        self.stride = stride
        self.planes = planes
        self.flags = flags
        self.index = index
        self.payload = payload

    def plane(self, which: int) -> bytes:
        size = self.stride * self.height
        return self.payload[which * size:(which + 1) * size]

    @property
    def gray4(self) -> bool:
        """The refresh behind this record was a 4-level grayscale pass."""
        return bool(self.flags & FLAG_GRAY4)

    @property
    def has_screen(self) -> bool:
        return self.planes > PLANE_SCREEN_LSB

    def screen_planes(self) -> tuple[bytes, bytes] | None:
        if not self.has_screen:
            return None
        return self.plane(PLANE_SCREEN_MSB), self.plane(PLANE_SCREEN_LSB)


def read_frames(path: str) -> list[Frame]:
    with open(path, "rb") as fh:
        blob = fh.read()
    frames: list[Frame] = []
    off = 0
    while off + HDR_SIZE <= len(blob):
        header = struct.unpack_from("<8I", blob, off)
        if header[0] != MAGIC:
            raise SystemExit(
                f"{path}: record at offset {off} has magic 0x{header[0]:08x}, "
                f"expected 0x{MAGIC:08x} (is this an X4 Pro panel frame dump?)")
        width, height, stride, planes = header[2], header[3], header[4], header[5]
        if stride * 8 != width:
            raise SystemExit(f"{path}: unsupported stride {stride} for width {width}")
        size = stride * height
        if off + HDR_SIZE + size * planes > len(blob):
            break
        frames.append(Frame(header, blob[off + HDR_SIZE:off + HDR_SIZE + size * planes]))
        off += HDR_SIZE + size * planes
    return frames


def _png(width: int, height: int, depth: int, raw: bytes) -> bytes:
    def chunk(tag: bytes, data: bytes) -> bytes:
        return (struct.pack(">I", len(data)) + tag + data +
                struct.pack(">I", zlib.crc32(tag + data) & 0xFFFFFFFF))

    ihdr = struct.pack(">IIBBBBB", width, height, depth, 0, 0, 0, 0)
    return (b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", ihdr) +
            chunk(b"IDAT", zlib.compress(raw, 9)) + chunk(b"IEND", b""))


def png_bytes(width: int, height: int, rows: list[bytes]) -> bytes:
    """1 bit per pixel greyscale PNG (0 = black, 1 = white)."""
    raw = b"".join(b"\x00" + row for row in rows)
    return _png(width, height, 1, raw)


def png_gray_bytes(width: int, height: int, levels: list[bytes]) -> bytes:
    """8 bit greyscale PNG from one level byte (0..3) per pixel."""
    table = bytes(LEVEL_INTENSITY)
    raw = b"".join(b"\x00" + bytes(map(table.__getitem__, row)) for row in levels)
    return _png(width, height, 8, raw)


_LEVEL_PAIRS: dict[tuple[int, int], bytes] = {}


def _pair_levels(msb: int, lsb: int) -> bytes:
    """One byte of MSB and LSB bits -> eight shade levels (0..3), MSB first."""
    key = (msb, lsb)
    got = _LEVEL_PAIRS.get(key)
    if got is None:
        got = bytes(((((msb >> bit) & 1) << 1) | ((lsb >> bit) & 1))
                    for bit in range(7, -1, -1))
        _LEVEL_PAIRS[key] = got
    return got


def levels_rows(frame: Frame) -> list[bytes] | None:
    """Screen levels (0..3 per pixel) in logical top-down order."""
    planes = frame.screen_planes()
    if planes is None:
        return None
    msb_plane, lsb_plane = planes
    stride = frame.stride
    rows: list[bytes] = []
    for y in range(frame.height):
        msb = msb_plane[y * stride:(y + 1) * stride]
        lsb = lsb_plane[y * stride:(y + 1) * stride]
        rows.append(b"".join(_pair_levels(m, l) for m, l in zip(msb, lsb)))
    if frame.flags & FLAG_BOTTOM_UP:
        rows.reverse()
    return rows


def stats(plane: bytes, width: int, height: int, label: str) -> dict:
    stride = width // 8
    total = len(plane) * 8
    white = sum(bin(byte).count("1") for byte in plane)
    black = total - white
    nonempty_rows = 0
    for y in range(height):
        row = plane[y * stride:(y + 1) * stride]
        if any(b != row[0] for b in row) or row[0] not in (0x00, 0xFF):
            nonempty_rows += 1
    return {
        "label": label,
        "bytes": len(plane),
        "pixels": total,
        "white": white,
        "black": black,
        "black_pct": 100.0 * black / total if total else 0.0,
        "nonempty_rows": nonempty_rows,
    }


def level_stats(levels: list[bytes]) -> dict:
    counts = [0, 0, 0, 0]
    nonempty_rows = 0
    for row in levels:
        if any(value != 0 for value in row):
            nonempty_rows += 1
        for value in row:
            counts[value] += 1
    total = sum(counts) or 1
    pct = [100.0 * n / total for n in counts]
    ink = pct[1] + pct[2] + pct[3]
    return {
        "bytes": total // 8,
        "pixels": total,
        "black_pct": ink,
        "nonempty_rows": nonempty_rows,
        "paper_pct": pct[0],
        "light_pct": pct[1],
        "dark_pct": pct[2],
        "black_level_pct": pct[3],
        "ink_pct": ink,
    }


def main() -> int:
    ap = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--input", default=DEFAULT_INPUT, help="frame dump written by QEMU")
    ap.add_argument("--out", default=DEFAULT_OUT, help="PNG output path")
    ap.add_argument("--plane", choices=("screen", "bw", "red"), default="screen",
                    help="composed screen (default) or one raw RAM plane")
    ap.add_argument("--index", type=int, default=-1, help="frame index (default: last)")
    ap.add_argument("--list", action="store_true", help="list every frame and exit")
    ap.add_argument("--stats-only", action="store_true", help="print statistics only")
    args = ap.parse_args()

    frames = read_frames(args.input)
    if not frames:
        print(f"{args.input}: no complete frame records", file=sys.stderr)
        return 1

    if args.list:
        for i, frame in enumerate(frames):
            print(f"{i:3d} index={frame.index} {frame.width}x{frame.height} "
                  f"stride={frame.stride} planes={frame.planes} flags={frame.flags}"
                  f"{' gray4' if frame.gray4 else ''}")
        return 0

    frame = frames[args.index]
    if args.plane == "screen" and frame.has_screen:
        levels = levels_rows(frame)
        st = level_stats(levels)
        print(f"frame {args.index}/{len(frames) - 1} (index {frame.index}): "
              f"{st['nonempty_rows']}/{frame.height} non-empty rows, "
              f"{st['ink_pct']:.1f}% ink, {st['pixels']} pixels")
        print(f"  levels: paper {st['paper_pct']:.1f}%, light {st['light_pct']:.1f}%, "
              f"dark {st['dark_pct']:.1f}%, black {st['black_level_pct']:.1f}% "
              f"({'gray4' if frame.gray4 else 'BW'})")
        if args.stats_only:
            return 0
        with open(args.out, "wb") as fh:
            fh.write(png_gray_bytes(frame.width, frame.height, levels))
        print(f"wrote {args.out}")
        return 0

    which = "bw" if args.plane == "screen" else args.plane
    plane = frame.plane(PLANES.index(which))
    st = stats(plane, frame.width, frame.height, which)
    print(f"frame {args.index}/{len(frames) - 1} (index {frame.index}): "
          f"{st['nonempty_rows']}/{frame.height} non-empty rows, "
          f"{st['black_pct']:.1f}% black, {st['pixels']} pixels")
    if args.stats_only:
        return 0
    rows = [plane[y * (frame.width // 8):(y + 1) * (frame.width // 8)]
            for y in range(frame.height)]
    if frame.flags & FLAG_BOTTOM_UP:
        rows.reverse()
    with open(args.out, "wb") as fh:
        fh.write(png_bytes(frame.width, frame.height, rows))
    print(f"wrote {args.out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
