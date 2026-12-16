#!/usr/bin/env python3
"""x4pro-gui.py — interactive live window for the Xteink X4 Pro QEMU line.

Starts ``tools/qemu/x4pro-boot.sh`` with ``X4PRO_OUT=build/qemu/x4pro-gui``,
shows the live 4-level grayscale panel frames from ``<out>/frame.bin`` in an
upright 480x800 portrait window, and injects input through the same chardev
line protocols as ``tools/qemu/x4pro-input.py``:

    mouse click       GT911 tap (touch.sock)
    mouse drag        GT911 swipe: down/move/up (touch.sock)
    Up / Down         physical Up / Down buttons (keys.sock)
    P                 physical Power button (keys.sock)
    H                 capacitive touch Home key (touch.sock)
    R                 restart QEMU with the same firmware
    O                 choose another firmware.bin with a file dialog
    F12               save the current upright frame as PNG
    Q / window close  quit and stop QEMU

The window is drawn with tkinter (standard library only; no PIL). If Tk is
not available for this Python, the script exits with a clear installation
hint instead of starting QEMU silently.

Firmware selection
------------------
``--fw-source auto`` (default) lets x4pro-boot.sh choose ``<out>/fw`` and then
``.pio/build/x4pro``. Use ``--fw-source pio`` for ``.pio/build/x4pro``,
``--fw-source snapshot`` for the saved ``build/qemu/x4pro/fw`` tree, or pass
``--fw-dir DIR`` / ``--firmware FILE`` explicitly. A firmware directory must
contain bootloader.bin, partitions.bin and firmware.bin (the same files
x4pro-boot.sh needs). ``O`` opens a dialog to pick another directory's
firmware.bin and restarts the emulator.

Panel and coordinate mapping
----------------------------
The QEMU panel dump is native 800x480 (SSD1677), while the Inkwell UI is
upright 480x800 portrait: logical portrait (x, y) is written to panel
pixel (px = y, py = 479 - x). This window composes the v2 screen planes
like tools/qemu/x4pro-frame.py and rotates the raw panel 90 degrees clockwise
so the displayed upright frame is (x = 479 - py, y = px).

The board profile applies swapXY + flipY to the portrait GT911, so a raw
GT911 report (X, Y) lands at the same logical portrait (x, y) in the upright
UI (this is what tools/qemu/x4pro-touch-smoke.sh relies on). Window clicks are
therefore converted to logical portrait (x in 0..479, y in 0..799) and sent
unchanged as the GT911 injection coordinates.

Fresh images
------------
``--fresh-flash`` and ``--fresh-sd`` set QEMU_FRESH_FLASH=1 / QEMU_FRESH_SD=1
for x4pro-boot.sh (they are passed on every restart); ``--no-sd`` sets
X4PRO_NO_SD=1. Other x4pro-boot.sh environment variables are inherited.
"""

from __future__ import annotations

import argparse
import base64
import os
import signal
import socket
import struct
import subprocess
import sys
import time
import zlib
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
DEFAULT_OUT = ROOT / "build" / "qemu" / "x4pro-gui"
BOOT_SCRIPT = ROOT / "tools" / "qemu" / "x4pro-boot.sh"
DEFAULT_PIO_FW = ROOT / ".pio" / "build" / "x4pro"
DEFAULT_SNAPSHOT_FW = ROOT / "build" / "qemu" / "x4pro" / "fw"

# The UI's logical portrait frame and the raw SSD1677 panel.
LOGICAL_W, LOGICAL_H = 480, 800
PANEL_W, PANEL_H = 800, 480

# Run x4pro-boot.sh with a long timeout; the window kills the process group on
# close (and on R/O restarts).
BOOT_SECONDS = 24 * 60 * 60

# X4PN frame dump format (see tools/qemu/x4pro-frame.py).
MAGIC = 0x4E503458  # "X4PN"
HDR_SIZE = 32
PLANE_BW = 0
PLANE_SCREEN_MSB = 2
PLANE_SCREEN_LSB = 3
FLAG_BOTTOM_UP = 0x1
FLAG_GRAY4 = 0x2
LEVEL_INTENSITY = (255, 170, 85, 0)  # paper, light gray, dark gray, black

KEY_CHARS = {"up": "u", "down": "d", "power": "p"}
KEYSYM_TO_BUTTON = {
    "Up": "up",
    "KP_Up": "up",
    "Down": "down",
    "KP_Down": "down",
    "p": "power",
    "P": "power",
}
DRAG_THRESHOLD_PX = 12         # logical portrait pixels before a press is a drag
MOVE_MIN_INTERVAL_S = 0.015    # throttle GT911 move lines like x4pro-input swipe
TAP_MIN_MS = 100               # short click -> GT911 'tap X Y MS' on release

_INTENSITY_TABLE = bytes(
    LEVEL_INTENSITY[value] if value < len(LEVEL_INTENSITY) else 255
    for value in range(256)
)
_LEVEL_PAIRS: dict[tuple[int, int], bytes] = {}
_BW_BYTE_LEVELS = tuple(
    bytes(0 if ((byte >> bit) & 1) else 3 for bit in range(7, -1, -1))
    for byte in range(256)
)


# --------------------------------------------------------------------------- #
# X4PN frame decoding and PNG composition
# --------------------------------------------------------------------------- #

class FrameError(Exception):
    """Malformed or unsupported X4PN frame dump."""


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
        return bool(self.flags & FLAG_GRAY4)

    @property
    def has_screen(self) -> bool:
        return self.planes > PLANE_SCREEN_LSB

    def screen_planes(self) -> tuple[bytes, bytes] | None:
        if not self.has_screen:
            return None
        return self.plane(PLANE_SCREEN_MSB), self.plane(PLANE_SCREEN_LSB)


def _pair_levels(msb: int, lsb: int) -> bytes:
    """One byte of MSB and LSB bits -> eight shade levels (0..3), MSB first."""
    key = (msb, lsb)
    got = _LEVEL_PAIRS.get(key)
    if got is None:
        got = bytes(
            ((((msb >> bit) & 1) << 1) | ((lsb >> bit) & 1))
            for bit in range(7, -1, -1)
        )
        _LEVEL_PAIRS[key] = got
    return got


def frame_levels_rows(frame: Frame) -> list[bytes]:
    """Return shade levels (0..3) in logical top-down panel rows."""
    if frame.width <= 0 or frame.height <= 0 or frame.stride <= 0:
        raise FrameError(
            f"invalid frame geometry {frame.width}x{frame.height} stride {frame.stride}"
        )
    if frame.stride * 8 < frame.width:
        raise FrameError(
            f"unsupported stride {frame.stride} for width {frame.width}"
        )
    plane_size = frame.stride * frame.height
    if len(frame.payload) < plane_size * frame.planes:
        raise FrameError("truncated frame payload")

    rows: list[bytes] = []
    planes = frame.screen_planes()
    if planes is not None:
        msb_plane, lsb_plane = planes
        stride = frame.stride
        for y in range(frame.height):
            msb = msb_plane[y * stride:(y + 1) * stride]
            lsb = lsb_plane[y * stride:(y + 1) * stride]
            rows.append(b"".join(_pair_levels(m, l) for m, l in zip(msb, lsb)))
    else:
        bw = frame.plane(PLANE_BW)
        stride = frame.stride
        for y in range(frame.height):
            row = bw[y * stride:(y + 1) * stride]
            rows.append(b"".join(_BW_BYTE_LEVELS[byte] for byte in row))

    if frame.stride * 8 != frame.width:
        rows = [row[:frame.width] for row in rows]
    if frame.flags & FLAG_BOTTOM_UP:
        rows.reverse()
    return rows


def _png(width: int, height: int, depth: int, raw: bytes) -> bytes:
    def chunk(tag: bytes, data: bytes) -> bytes:
        return (
            struct.pack(">I", len(data)) + tag + data
            + struct.pack(">I", zlib.crc32(tag + data) & 0xFFFFFFFF)
        )

    ihdr = struct.pack(">IIBBBBB", width, height, depth, 0, 0, 0, 0)
    return (
        b"\x89PNG\r\n\x1a\n"
        + chunk(b"IHDR", ihdr)
        + chunk(b"IDAT", zlib.compress(raw, 6))
        + chunk(b"IEND", b"")
    )


def png_gray_bytes(width: int, height: int, rows: list[bytes]) -> bytes:
    """8-bit grayscale PNG from one intensity byte (0..255) per pixel."""
    raw = b"".join(b"\x00" + row for row in rows)
    return _png(width, height, 8, raw)


def render_frame_png(frame: Frame, out_w: int = LOGICAL_W,
                     out_h: int = LOGICAL_H) -> bytes:
    """Compose an X4PN frame and rotate it into the upright portrait PNG.

    Raw panel (px, py) is displayed at logical portrait
    (x = PANEL_H - 1 - py, y = px), i.e. the raw 800x480 frame rotated 90
    degrees clockwise to 480x800.
    """
    levels = frame_levels_rows(frame)
    src_w, src_h = frame.width, frame.height
    if out_w < 1 or out_h < 1:
        raise ValueError("output size must be positive")

    # The X4 Pro panel is 800x480; keep the same mapping if a different
    # geometry arrives by deriving the portrait dimensions from the frame.
    portrait_w, portrait_h = src_h, src_w
    src_rows_for_col = [
        src_h - 1 - min(portrait_w - 1, col * portrait_w // out_w)
        for col in range(out_w)
    ]
    row_logical = [
        min(portrait_h - 1, row * portrait_h // out_h)
        for row in range(out_h)
    ]

    out_rows: list[bytes] = []
    for y_logical in row_logical:
        if y_logical >= src_w:
            out_rows.append(bytes([255]) * out_w)
            continue
        strip = bytes(levels[src_row][y_logical] for src_row in src_rows_for_col)
        out_rows.append(strip.translate(_INTENSITY_TABLE))
    return png_gray_bytes(out_w, out_h, out_rows)


class FrameStream:
    """Incrementally tail an X4PN ``frame.bin`` written by QEMU."""

    def __init__(self, path: Path):
        self.path = Path(path)
        self._file = None
        self._ident: tuple[int, int] | None = None
        self._offset = 0
        self._buf = bytearray()
        self.frames_seen = 0
        self.reset()

    def reset(self) -> None:
        self.close()
        self._ident = None
        self._offset = 0
        self._buf.clear()
        self.frames_seen = 0

    def close(self) -> None:
        if self._file is not None:
            try:
                self._file.close()
            except OSError:
                pass
            self._file = None

    def _reopen(self, ident: tuple[int, int]) -> None:
        self.close()
        self._file = self.path.open("rb")
        self._ident = ident
        self._offset = 0
        self._buf.clear()

    def poll(self) -> list[Frame]:
        try:
            stat = self.path.stat()
        except FileNotFoundError:
            self.close()
            self._ident = None
            self._offset = 0
            self._buf.clear()
            return []

        ident = (stat.st_dev, stat.st_ino)
        if self._file is None or ident != self._ident:
            self._reopen(ident)
        elif stat.st_size < self._offset:
            # Same inode truncated/recreated in place.
            self._reopen(ident)

        if stat.st_size <= self._offset:
            return []

        self._file.seek(self._offset)
        data = self._file.read(stat.st_size - self._offset)
        if not data:
            return []
        self._offset += len(data)
        self._buf.extend(data)

        frames: list[Frame] = []
        while len(self._buf) >= HDR_SIZE:
            header = struct.unpack_from("<8I", self._buf, 0)
            magic, _version, width, height, stride, planes, _flags, _index = header
            if magic != MAGIC:
                raise FrameError(
                    f"record at frame {self.frames_seen} has magic 0x{magic:08x}, "
                    f"expected 0x{MAGIC:08x}"
                )
            if not (width and height and stride and 1 <= planes <= 8):
                raise FrameError(
                    f"invalid record header {width}x{height} stride={stride} "
                    f"planes={planes}"
                )
            if stride * 8 < width:
                raise FrameError(
                    f"unsupported stride {stride} for width {width}"
                )
            total = HDR_SIZE + stride * height * planes
            if len(self._buf) < total:
                break
            payload = bytes(self._buf[HDR_SIZE:total])
            del self._buf[:total]
            frames.append(Frame(header, payload))
            self.frames_seen += 1
        return frames


# --------------------------------------------------------------------------- #
# Geometry helpers
# --------------------------------------------------------------------------- #

def clamp(value: int, low: int, high: int) -> int:
    return low if value < low else high if value > high else value


def canvas_to_logical(cx: float, cy: float, canvas_w: int, canvas_h: int) -> tuple[int, int]:
    """Map a window/canvas point to upright logical portrait GT911 coordinates.

    The visible image is the upright 480x800 portrait view, and injected GT911
    (X, Y) == logical portrait (x, y) (see module docstring). Coordinates are
    clamped into the valid logical frame.
    """
    if canvas_w <= 0 or canvas_h <= 0:
        return 0, 0
    # Same linear mapping used when the upright image is scaled.
    x = int(cx * LOGICAL_W / canvas_w)
    y = int(cy * LOGICAL_H / canvas_h)
    return clamp(x, 0, LOGICAL_W - 1), clamp(y, 0, LOGICAL_H - 1)


def repo_path(value: str) -> Path:
    path = Path(value).expanduser()
    return path if path.is_absolute() else (ROOT / path)


def display_path(path: Path) -> str:
    try:
        return str(path.relative_to(ROOT))
    except ValueError:
        return str(path)


# --------------------------------------------------------------------------- #
# Socket input (same line protocols as tools/qemu/x4pro-input.py)
# --------------------------------------------------------------------------- #

def connect_unix(path: Path, timeout: float = 0.2) -> socket.socket:
    """Connect to a QEMU chardev Unix socket, retrying until ``timeout``."""
    deadline = time.monotonic() + max(0.0, timeout)
    last_error: OSError | None = None
    while True:
        sock = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        try:
            sock.settimeout(0.15)
            sock.connect(str(path))
            return sock
        except OSError as exc:
            last_error = exc
            sock.close()
        if time.monotonic() >= deadline:
            raise OSError(last_error) if last_error else OSError("connection failed")
        time.sleep(0.02)


def send_bytes(path: Path, data: bytes, timeout: float = 0.15) -> bool:
    try:
        sock = connect_unix(path, timeout)
    except OSError:
        return False
    try:
        sock.sendall(data)
        return True
    except OSError:
        return False
    finally:
        try:
            sock.close()
        except OSError:
            pass


def send_line(path: Path, line: str, timeout: float = 0.15) -> bool:
    return send_bytes(path, (line + "\n").encode("ascii"), timeout)


# --------------------------------------------------------------------------- #
# Process-tree cleanup (GNU timeout gives QEMU its own process group)
# --------------------------------------------------------------------------- #

def _proc_stat_fields(pid: int) -> list[str] | None:
    try:
        text = Path(f"/proc/{pid}/stat").read_text(encoding="ascii", errors="replace")
    except OSError:
        return None
    close = text.rfind(")")
    if close < 0:
        return None
    fields = text[close + 2:].split()
    return fields if len(fields) >= 2 else None


def _pid_alive(pid: int) -> bool:
    fields = _proc_stat_fields(pid)
    if fields is not None and fields[0] == "Z":
        return False
    try:
        os.kill(pid, 0)
        return True
    except ProcessLookupError:
        return False
    except OSError:
        return True


def _descendant_pids(root_pid: int) -> list[int]:
    """Walk /proc to collect descendants (used because timeout re-parents QEMU)."""
    children: dict[int, list[int]] = {}
    try:
        entries = os.listdir("/proc")
    except OSError:
        return []
    for entry in entries:
        if not entry.isdigit():
            continue
        pid = int(entry)
        fields = _proc_stat_fields(pid)
        if fields is None:
            continue
        try:
            ppid = int(fields[1])
        except ValueError:
            continue
        children.setdefault(ppid, []).append(pid)
    result: list[int] = []
    stack = [root_pid]
    seen = {root_pid}
    while stack:
        parent = stack.pop()
        for child in children.get(parent, []):
            if child in seen:
                continue
            seen.add(child)
            result.append(child)
            stack.append(child)
    return result


def _signal_pids(pids: list[int], sig: int) -> None:
    for pid in pids:
        try:
            os.kill(pid, sig)
        except OSError:
            pass


# --------------------------------------------------------------------------- #
# tkinter application
# --------------------------------------------------------------------------- #

class App:
    def __init__(self, args, tk, root, filedialog):
        self.args = args
        self.tk = tk
        self.root = root
        self.filedialog = filedialog

        self.out_dir = repo_path(args.out).resolve()
        self.out_dir.mkdir(parents=True, exist_ok=True)
        self.screenshot_path = (
            repo_path(args.screenshot) if args.screenshot
            else self.out_dir / "gui-frame.png"
        )
        self.frame_path = self.out_dir / "frame.bin"
        self.reader = FrameStream(self.frame_path)

        self.fw_source = args.fw_source
        self.fw_dir: Path | None = None
        if args.firmware:
            self.fw_dir = repo_path(args.firmware).parent
        elif args.fw_dir:
            self.fw_dir = repo_path(args.fw_dir)
        self.active_fw_dir: Path | None = None

        self.proc: subprocess.Popen | None = None
        self._boot_log_fh = None
        self._boot_log_path = self.out_dir / "gui-boot.log"
        self.boot_started = 0.0
        self.touch_sock = self.out_dir / "touch.sock"
        self.keys_sock = self.out_dir / "keys.sock"

        self.frames_seen = 0
        self.last_frame_at = 0.0
        self.current_frame: Frame | None = None
        self.message = ""
        self.quitting = False

        self.held_buttons: set[str] = set()
        self.gesture_sock: socket.socket | None = None
        self.gesture_down = False
        self.gesture_moved = False
        self.gesture_start = (0, 0)
        self.gesture_last_sent = (0, 0)
        self.gesture_press_at = 0.0
        self.gesture_last_move_at = 0.0

        self.photo = None
        self.image_item = None
        self.placeholder_item = None
        self.status_var = tk.StringVar(master=root, value="")
        self._last_status_at = 0.0

        title_name = self.fw_dir.name if self.fw_dir else self.fw_source
        self.root.title(f"X4 Pro QEMU — {title_name}")
        self.root.protocol("WM_DELETE_WINDOW", self.quit)

        # Auto-fit the upright 480x800 portrait frame into the screen; 1:1 when
        # there is room, smaller on short displays.
        if args.scale is None:
            try:
                screen_h = int(self.root.winfo_screenheight())
            except Exception:
                screen_h = 900
            fit = (screen_h - 170) / float(LOGICAL_H)
            scale = round(max(0.5, min(1.0, fit)), 2)
        else:
            scale = args.scale
        self.scale = scale
        self.canvas_w = max(120, int(round(LOGICAL_W * scale)))
        self.canvas_h = max(200, int(round(LOGICAL_H * scale)))

        self._build_ui()

        self.root.after(50, self.poll)
        self.launch_qemu()

    # -- UI ----------------------------------------------------------------- #
    def _build_ui(self) -> None:
        tk = self.tk
        top = tk.Frame(self.root)
        top.pack(side=tk.TOP, fill=tk.X)
        status = tk.Label(
            top, textvariable=self.status_var, anchor="w", justify="left",
            font="TkFixedFont", padx=6, pady=3,
        )
        status.pack(fill=tk.X)

        self.canvas = tk.Canvas(
            self.root, width=self.canvas_w, height=self.canvas_h,
            highlightthickness=0, background="white",
        )
        self.canvas.pack()
        self.placeholder_item = self.canvas.create_text(
            self.canvas_w // 2, self.canvas_h // 2,
            text="waiting for QEMU panel frames…", width=max(80, self.canvas_w - 40),
            justify="center", fill="#555", font=("TkDefaultFont", 11),
        )
        self.canvas.bind("<ButtonPress-1>", self.on_mouse_press)
        self.canvas.bind("<B1-Motion>", self.on_mouse_motion)
        self.canvas.bind("<ButtonRelease-1>", self.on_mouse_release)

        controls = tk.Frame(self.root)
        controls.pack(side=tk.TOP, fill=tk.X, padx=4, pady=3)
        tk.Button(controls, text="Up", width=5,
                  command=lambda: self.tap_key("up")).pack(side=tk.LEFT, padx=1)
        tk.Button(controls, text="Down", width=5,
                  command=lambda: self.tap_key("down")).pack(side=tk.LEFT, padx=1)
        tk.Button(controls, text="Power", width=6,
                  command=lambda: self.tap_key("power")).pack(side=tk.LEFT, padx=1)
        tk.Button(controls, text="Home", width=6,
                  command=self.tap_home).pack(side=tk.LEFT, padx=1)
        tk.Button(controls, text="Restart", width=8,
                  command=self.restart).pack(side=tk.LEFT, padx=(12, 1))
        tk.Button(controls, text="Choose…", width=8,
                  command=self.choose_firmware).pack(side=tk.LEFT, padx=1)
        tk.Button(controls, text="Quit", width=6,
                  command=self.quit).pack(side=tk.RIGHT, padx=1)

        hint = tk.Label(
            self.root, anchor="w", justify="left", padx=6, pady=2, fg="#333",
            text=("Click=tap  Drag=swipe | Keys: Up/Down/Power, H=Home, "
                  "R=restart, O=choose, F12=PNG, Q=quit"),
        )
        hint.pack(side=tk.TOP, fill=tk.X)

        self.root.bind("<KeyPress>", self.on_key_press)
        self.root.bind("<KeyRelease>", self.on_key_release)
        self.root.bind("<FocusOut>", self.on_focus_out)

    def show_placeholder(self, text: str) -> None:
        if self.image_item is not None:
            self.canvas.delete(self.image_item)
            self.image_item = None
        self.photo = None
        if self.placeholder_item is not None:
            self.canvas.itemconfigure(self.placeholder_item, text=text, state="normal")

    def display_frame(self, frame: Frame) -> None:
        png = render_frame_png(frame, self.canvas_w, self.canvas_h)
        try:
            encoded = base64.b64encode(png).decode("ascii")
            self.photo = self.tk.PhotoImage(master=self.root, data=encoded)
        except Exception:
            # Some Tk builds reject -data PNG; a file next to the frame dump
            # is a reliable fallback.
            fallback = self.out_dir / "gui-display.png"
            fallback.write_bytes(png)
            self.photo = self.tk.PhotoImage(master=self.root, file=str(fallback))
        if self.image_item is None:
            self.image_item = self.canvas.create_image(
                0, 0, anchor="nw", image=self.photo
            )
        else:
            self.canvas.itemconfigure(self.image_item, image=self.photo)
        if self.placeholder_item is not None:
            self.canvas.itemconfigure(self.placeholder_item, state="hidden")

    # -- firmware / QEMU lifecycle ------------------------------------------ #
    def selected_fw_dir(self) -> Path | None:
        if self.fw_dir is not None:
            return self.fw_dir
        if self.fw_source == "pio":
            return DEFAULT_PIO_FW
        if self.fw_source == "snapshot":
            return DEFAULT_SNAPSHOT_FW
        # auto: mirror x4pro-boot.sh, including an inherited X4PRO_FW_DIR.
        env_fw = os.environ.get("X4PRO_FW_DIR")
        if env_fw:
            return repo_path(env_fw)
        snapshot = self.out_dir / "fw"
        if (snapshot / "firmware.bin").is_file():
            return snapshot
        if (DEFAULT_PIO_FW / "firmware.bin").is_file():
            return DEFAULT_PIO_FW
        return None

    def launch_qemu(self) -> None:
        self.reader.reset()
        self.current_frame = None
        self.frames_seen = 0
        self.last_frame_at = 0.0
        self.out_dir.mkdir(parents=True, exist_ok=True)

        fw_dir = self.selected_fw_dir()
        if fw_dir is None:
            self.active_fw_dir = None
            self.message = (
                "no X4 Pro firmware: build with .venv/bin/pio run -e x4pro "
                "or press O to choose"
            )
            self.show_placeholder(self.message)
            self.update_status()
            return
        missing = [
            name for name in ("bootloader.bin", "partitions.bin", "firmware.bin")
            if not (fw_dir / name).is_file()
        ]
        if missing:
            self.active_fw_dir = fw_dir
            self.message = (
                f"cannot boot {display_path(fw_dir)}: missing {', '.join(missing)} "
                "— press O to choose a firmware directory"
            )
            self.show_placeholder(self.message)
            self.update_status()
            return
        if not BOOT_SCRIPT.is_file():
            self.active_fw_dir = fw_dir
            self.message = f"missing boot helper: {display_path(BOOT_SCRIPT)}"
            self.show_placeholder(self.message)
            self.update_status()
            return

        env = os.environ.copy()
        env["X4PRO_OUT"] = str(self.out_dir)
        env["X4PRO_FW_DIR"] = str(fw_dir)
        if self.args.fresh_flash:
            env["QEMU_FRESH_FLASH"] = "1"
        if self.args.fresh_sd:
            env["QEMU_FRESH_SD"] = "1"
        if self.args.no_sd:
            env["X4PRO_NO_SD"] = "1"

        raw_touch = env.get("X4PRO_TOUCH_SOCK") or str(self.out_dir / "touch.sock")
        raw_keys = env.get("X4PRO_KEYS_SOCK") or str(self.out_dir / "keys.sock")
        touch_path = Path(raw_touch).expanduser()
        if not touch_path.is_absolute():
            touch_path = ROOT / touch_path
        keys_path = Path(raw_keys).expanduser()
        if not keys_path.is_absolute():
            keys_path = ROOT / keys_path
        env["X4PRO_TOUCH_SOCK"] = str(touch_path)
        env["X4PRO_KEYS_SOCK"] = str(keys_path)
        self.touch_sock = touch_path
        self.keys_sock = keys_path

        try:
            log_fh = self._boot_log_path.open("wb")
        except OSError as exc:
            self.active_fw_dir = fw_dir
            self.message = f"cannot open {display_path(self._boot_log_path)}: {exc}"
            self.show_placeholder(self.message)
            self.update_status()
            return

        try:
            proc = subprocess.Popen(
                ["bash", str(BOOT_SCRIPT), str(BOOT_SECONDS)],
                cwd=str(ROOT), env=env, stdin=subprocess.DEVNULL,
                stdout=log_fh, stderr=subprocess.STDOUT, start_new_session=True,
            )
        except OSError as exc:
            log_fh.close()
            self.active_fw_dir = fw_dir
            self.message = f"cannot start {display_path(BOOT_SCRIPT)}: {exc}"
            self.show_placeholder(self.message)
            self.update_status()
            return

        self._boot_log_fh = log_fh
        self.proc = proc
        self.active_fw_dir = fw_dir
        self.boot_started = time.monotonic()
        self.message = ""
        self.show_placeholder("starting QEMU…")
        self.root.title(
            f"X4 Pro QEMU — {display_path(fw_dir / 'firmware.bin')}"
        )
        self.update_status()

    def _close_boot_log(self) -> None:
        if self._boot_log_fh is not None:
            try:
                self._boot_log_fh.close()
            except OSError:
                pass
            self._boot_log_fh = None

    def _boot_log_tail(self) -> str:
        try:
            size = self._boot_log_path.stat().st_size
            with self._boot_log_path.open("rb") as fh:
                fh.seek(max(0, size - 4096))
                text = fh.read().decode("utf-8", "replace")
        except OSError:
            return ""
        lines = [line.strip() for line in text.splitlines() if line.strip()]
        for line in reversed(lines):
            if line.startswith("help:"):
                continue
            return line[:100]
        return ""

    def stop_qemu(self) -> None:
        proc = self.proc
        self.proc = None
        if proc is not None and proc.poll() is None:
            # x4pro-boot.sh runs QEMU under GNU timeout, which places the child
            # in its own process group; a plain killpg on the wrapper may miss
            # QEMU. Signal the wrapper, its process group, and every descendant
            # found in /proc, then escalate to SIGKILL if anything survives.
            descendants = _descendant_pids(proc.pid)
            targets = list(reversed(descendants)) + [proc.pid]
            try:
                os.killpg(proc.pid, signal.SIGTERM)
            except OSError:
                pass
            _signal_pids(targets, signal.SIGTERM)
            try:
                proc.terminate()
            except OSError:
                pass
            deadline = time.monotonic() + 1.0
            while time.monotonic() < deadline:
                if proc.poll() is not None and not any(
                    _pid_alive(pid) for pid in descendants
                ):
                    break
                time.sleep(0.05)
            survivors = [pid for pid in targets if _pid_alive(pid)]
            for pid in list(survivors):
                survivors.extend(
                    p for p in _descendant_pids(pid) if p not in survivors
                )
            if proc.poll() is None or survivors:
                try:
                    os.killpg(proc.pid, signal.SIGKILL)
                except OSError:
                    pass
                _signal_pids(sorted(survivors, reverse=True), signal.SIGKILL)
                if proc.poll() is None:
                    try:
                        proc.kill()
                    except OSError:
                        pass
            try:
                proc.wait(timeout=2.0)
            except subprocess.TimeoutExpired:
                pass
        self._close_boot_log()
        for sock_path in (self.touch_sock, self.keys_sock):
            try:
                sock_path.unlink(missing_ok=True)
            except OSError:
                pass

    def restart(self) -> None:
        self.release_inputs()
        self.stop_qemu()
        self.reader.reset()
        self.current_frame = None
        self.frames_seen = 0
        self.last_frame_at = 0.0
        self.message = ""
        self.show_placeholder("restarting QEMU…")
        self.launch_qemu()

    def choose_firmware(self) -> None:
        start = self.active_fw_dir or self.fw_dir or DEFAULT_PIO_FW
        if not start.is_dir():
            start = ROOT
        try:
            chosen = self.filedialog.askopenfilename(
                parent=self.root,
                title="Choose X4 Pro firmware.bin",
                initialdir=str(start),
                filetypes=[("Firmware image", "*.bin"), ("All files", "*")],
            )
        except Exception as exc:
            self.message = f"file dialog failed: {exc}"
            self.update_status()
            return
        if not chosen:
            return
        path = Path(chosen)
        if not path.is_file():
            self.message = f"not a file: {path}"
            self.update_status()
            return
        directory = path.parent
        missing = [
            name for name in ("bootloader.bin", "partitions.bin", "firmware.bin")
            if not (directory / name).is_file()
        ]
        if missing:
            self.message = (
                f"cannot boot {path.name}: {directory} is missing "
                f"{', '.join(missing)}"
            )
            self.update_status()
            return
        self.fw_dir = directory
        self.restart()

    # -- socket input ------------------------------------------------------- #
    def _send_keys(self, char: str) -> bool:
        ok = send_bytes(self.keys_sock, char.encode("ascii"), 0.12)
        if not ok:
            self.message = "keys socket not ready (is QEMU running?)"
        return ok

    def key_down(self, button: str) -> None:
        if button in self.held_buttons:
            return
        if self.proc is None or self.proc.poll() is not None:
            self.message = "QEMU is not running"
            self.update_status()
            return
        if self._send_keys(KEY_CHARS[button]):
            self.held_buttons.add(button)
            self.message = ""
            self.update_status()

    def key_up(self, button: str) -> None:
        if button not in self.held_buttons:
            return
        self._send_keys(KEY_CHARS[button].upper())
        self.held_buttons.discard(button)
        self.update_status()

    def tap_key(self, button: str) -> None:
        self.key_down(button)
        if button in self.held_buttons:
            self.root.after(80, lambda b=button: self.key_up(b))

    def tap_home(self) -> None:
        if self.proc is None or self.proc.poll() is not None:
            self.message = "QEMU is not running"
            self.update_status()
            return
        if send_line(self.touch_sock, "home-tap 80", 0.15):
            self.message = ""
        else:
            self.message = "touch socket not ready (is QEMU running?)"
        self.update_status()

    def _reset_gesture_state(self) -> None:
        self.gesture_down = False
        self.gesture_moved = False
        self.gesture_last_sent = (0, 0)
        self.gesture_last_move_at = 0.0

    def _close_gesture_socket(self, release: bool = False) -> None:
        sock = self.gesture_sock
        if sock is not None:
            if release and self.gesture_down:
                try:
                    sock.sendall(b"up\n")
                except OSError:
                    pass
            try:
                sock.close()
            except OSError:
                pass
        self.gesture_sock = None
        self._reset_gesture_state()

    def _gesture_send(self, line: str) -> bool:
        sock = self.gesture_sock
        if sock is None:
            return False
        try:
            sock.sendall((line + "\n").encode("ascii"))
            return True
        except OSError:
            try:
                sock.close()
            except OSError:
                pass
            self.gesture_sock = None
            self._reset_gesture_state()
            self.message = "touch socket write failed"
            self.update_status()
            return False

    def on_mouse_press(self, event) -> None:
        self.canvas.focus_set()
        if self.proc is None or self.proc.poll() is not None:
            self.message = "QEMU is not running"
            self.update_status()
            return
        self._close_gesture_socket(release=True)
        x, y = canvas_to_logical(event.x, event.y, self.canvas_w, self.canvas_h)
        try:
            sock = connect_unix(self.touch_sock, 0.2)
            sock.sendall(f"down {x} {y}\n".encode("ascii"))
        except OSError:
            self.message = "touch socket not ready (is QEMU running?)"
            self.update_status()
            return
        self.gesture_sock = sock
        self.gesture_down = True
        self.gesture_moved = False
        self.gesture_start = (x, y)
        self.gesture_last_sent = (x, y)
        self.gesture_press_at = time.monotonic()
        self.gesture_last_move_at = 0.0
        self.message = ""
        self.update_status()

    def on_mouse_motion(self, event) -> None:
        if not self.gesture_down or self.gesture_sock is None:
            return
        x, y = canvas_to_logical(event.x, event.y, self.canvas_w, self.canvas_h)
        dx = x - self.gesture_start[0]
        dy = y - self.gesture_start[1]
        if not self.gesture_moved and max(abs(dx), abs(dy)) < DRAG_THRESHOLD_PX:
            return
        now = time.monotonic()
        if self.gesture_moved:
            lx, ly = self.gesture_last_sent
            if max(abs(x - lx), abs(y - ly)) < 2:
                return
            if now - self.gesture_last_move_at < MOVE_MIN_INTERVAL_S:
                return
        if self._gesture_send(f"move {x} {y}"):
            self.gesture_moved = True
            self.gesture_last_sent = (x, y)
            self.gesture_last_move_at = now

    def on_mouse_release(self, event) -> None:
        if not self.gesture_down or self.gesture_sock is None:
            self._close_gesture_socket(release=False)
            return
        x, y = canvas_to_logical(event.x, event.y, self.canvas_w, self.canvas_h)
        duration = time.monotonic() - self.gesture_press_at
        if not self.gesture_moved:
            if duration < 0.08:
                # Very short click: let the GT911 model hold the contact for
                # TAP_MIN_MS so the firmware's polling cannot miss it.
                self._gesture_send(f"tap {x} {y} {TAP_MIN_MS}")
            else:
                self._gesture_send("up")
        else:
            if (x, y) != self.gesture_last_sent:
                self._gesture_send(f"move {x} {y}")
            self._gesture_send("up")
        # The release was already sent (tap's timer or an explicit up), so close
        # without injecting a second up that would cancel a short-click tap timer.
        self._close_gesture_socket(release=False)

    def release_inputs(self) -> None:
        for button in list(self.held_buttons):
            send_bytes(self.keys_sock, KEY_CHARS[button].upper().encode("ascii"), 0.12)
        self.held_buttons.clear()
        self._close_gesture_socket(release=True)

    # -- keyboard / window events ------------------------------------------ #
    def on_key_press(self, event) -> str | None:
        name = event.keysym
        if name in ("q", "Q"):
            self.quit()
            return "break"
        if name in ("r", "R"):
            self.restart()
            return "break"
        if name in ("o", "O"):
            self.choose_firmware()
            return "break"
        if name in ("h", "H"):
            self.tap_home()
            return "break"
        if name == "F12":
            self.take_screenshot()
            return "break"
        button = KEYSYM_TO_BUTTON.get(name)
        if button is not None:
            self.key_down(button)
            return "break"
        return None

    def on_key_release(self, event) -> str | None:
        button = KEYSYM_TO_BUTTON.get(event.keysym)
        if button is not None:
            self.key_up(button)
            return "break"
        return None

    def on_focus_out(self, _event) -> None:
        self.release_inputs()
        self.update_status()

    def take_screenshot(self) -> None:
        if self.current_frame is None:
            self.message = "no panel frame to save yet"
            self.update_status()
            return
        try:
            png = render_frame_png(self.current_frame, LOGICAL_W, LOGICAL_H)
            self.screenshot_path.parent.mkdir(parents=True, exist_ok=True)
            self.screenshot_path.write_bytes(png)
        except (OSError, FrameError) as exc:
            self.message = f"screenshot failed: {exc}"
            self.update_status()
            return
        self.message = f"screenshot: {display_path(self.screenshot_path)}"
        print(f"screenshot: {self.screenshot_path}", flush=True)
        self.update_status()

    # -- status / polling --------------------------------------------------- #
    def firmware_label(self) -> str:
        if self.active_fw_dir is not None:
            return display_path(self.active_fw_dir / "firmware.bin")
        if self.fw_dir is not None:
            return display_path(self.fw_dir / "firmware.bin")
        return self.fw_source

    def update_status(self) -> None:
        if self.quitting:
            return
        parts = [self.firmware_label()]
        parts.append(f"frames {self.frames_seen}")
        if self.last_frame_at:
            parts.append(f"frame {time.monotonic() - self.last_frame_at:.1f}s")
        if self.proc is not None and self.proc.poll() is None:
            parts.append(f"QEMU up {time.monotonic() - self.boot_started:.1f}s")
        else:
            parts.append("QEMU stopped")
        if self.held_buttons:
            parts.append("keys:" + ",".join(sorted(self.held_buttons)))
        if self.gesture_down:
            parts.append("touch:down")
        if self.message:
            parts.append(self.message)
        self.status_var.set(" | ".join(parts)[:160])
        self._last_status_at = time.monotonic()

    def poll(self) -> None:
        if self.quitting:
            return
        # Detect QEMU/boot wrapper exit.
        if self.proc is not None:
            rc = self.proc.poll()
            if rc is not None:
                self.proc = None
                self._close_boot_log()
                self._close_gesture_socket(release=False)
                self.held_buttons.clear()
                tail = self._boot_log_tail()
                self.message = f"QEMU exited (rc={rc}); press R to restart"
                if tail:
                    self.message += f": {tail}"
                self.show_placeholder(self.message)
                self.update_status()

        # Poll the panel frame dump.
        try:
            frames = self.reader.poll()
        except (FrameError, OSError) as exc:
            self.message = f"frame dump error: {exc}"
            self.reader.reset()
            frames = []
        if frames:
            frame = frames[-1]
            self.current_frame = frame
            self.frames_seen = self.reader.frames_seen
            self.last_frame_at = time.monotonic()
            self.message = ""
            try:
                self.display_frame(frame)
            except Exception as exc:
                self.message = f"cannot display frame: {exc}"
        now = time.monotonic()
        if now - self._last_status_at >= 0.1:
            self.update_status()
        self.root.after(50, self.poll)

    def quit(self) -> None:
        if self.quitting:
            return
        self.quitting = True
        self.release_inputs()
        self.stop_qemu()
        self.reader.close()
        try:
            self.root.destroy()
        except Exception:
            pass


# --------------------------------------------------------------------------- #
# main
# --------------------------------------------------------------------------- #

def parse_args(argv: list[str]) -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description=__doc__,
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    parser.add_argument(
        "--out", default=str(DEFAULT_OUT),
        help="output directory for flash/sd/frame.bin/sockets (default: build/qemu/x4pro-gui)",
    )
    parser.add_argument(
        "--fw-source", choices=("auto", "pio", "snapshot"), default="auto",
        help="auto: <out>/fw then .pio/build/x4pro; pio: .pio/build/x4pro; "
             "snapshot: build/qemu/x4pro/fw",
    )
    parser.add_argument(
        "--fw-dir", default="",
        help="firmware directory with bootloader.bin, partitions.bin, firmware.bin "
             "(overrides --fw-source)",
    )
    parser.add_argument(
        "--firmware", default="",
        help="firmware.bin path; its directory must also hold bootloader.bin "
             "and partitions.bin (overrides --fw-source/--fw-dir)",
    )
    parser.add_argument(
        "--fresh-flash", action="store_true",
        help="set QEMU_FRESH_FLASH=1: rebuild the 16 MB flash image with blank NVS",
    )
    parser.add_argument(
        "--fresh-sd", action="store_true",
        help="set QEMU_FRESH_SD=1: recreate the SD image seeded from build/qemu/sd-books",
    )
    parser.add_argument(
        "--no-sd", action="store_true",
        help="set X4PRO_NO_SD=1: boot with no SD card inserted",
    )
    parser.add_argument(
        "--scale", type=float, default=None, metavar="FACTOR",
        help="scale of the upright 480x800 portrait panel (default: auto-fit, max 1.0)",
    )
    parser.add_argument(
        "--screenshot", default="",
        help="PNG output for F12 (default: <out>/gui-frame.png)",
    )
    args = parser.parse_args(argv)
    if args.scale is not None and not (0.25 <= args.scale <= 3.0):
        parser.error("--scale must be between 0.25 and 3.0")
    if args.firmware and args.fw_dir:
        parser.error("use either --firmware or --fw-dir, not both")
    return args


def main(argv: list[str]) -> int:
    args = parse_args(argv)
    try:
        import tkinter as tk
        from tkinter import filedialog
    except Exception as exc:
        print(
            "x4pro-gui.py: Python tkinter/Tk is not available for this "
            "interpreter:\n"
            f"  {exc}\n"
            "Install the Tk runtime for this Python (e.g. libtk/libtcl or "
            "python3-tk) and retry.\n"
            "Without a window, use tools/qemu/x4pro-boot.sh with "
            "tools/qemu/x4pro-frame.py and tools/qemu/x4pro-input.py.",
            file=sys.stderr,
        )
        return 2
    try:
        root = tk.Tk()
    except Exception as exc:
        print(
            "x4pro-gui.py: cannot open the Tk window (is DISPLAY/WAYLAND_DISPLAY "
            f"set?): {exc}",
            file=sys.stderr,
        )
        return 2
    app = App(args, tk, root, filedialog)
    try:
        root.mainloop()
    except KeyboardInterrupt:
        app.quit()
        return 130
    finally:
        if not app.quitting:
            app.quit()
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
