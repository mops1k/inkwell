#!/usr/bin/env python3
"""x4pro-gui-x11.py — X11 (ctypes) fallback for tools/qemu/x4pro-gui.py.

The main x4pro-gui tool uses tkinter; this environment has no Tk runtime, so
this companion draws the same live X4 Pro panel with libX11 through ctypes
(like tools/qemu/x3-gui.py) and reuses the frame decoder, socket helpers and
QEMU lifecycle from x4pro-gui.py.

Keys: Up/Down/P = physical Up/Down/Power, H = Home, R = restart,
Q = quit, F12 = save current upright frame as PNG.
Mouse: click = GT911 tap, drag = GT911 swipe.
"""

from __future__ import annotations

import argparse
import ctypes
import ctypes.util
import importlib.util
import os
import select
import signal
import socket
import subprocess
import sys
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
_spec = importlib.util.spec_from_file_location("x4pro_gui_helpers", HERE / "x4pro-gui.py")
xg = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(xg)

STATUS_H = 36
HINT_H = 22
WIN_W = xg.LOGICAL_W
WIN_H = STATUS_H + xg.LOGICAL_H + HINT_H
CHAR_W, CHAR_H = 6, 13
STATUS_BASELINE = 15
MESSAGE_BASELINE = 31
HINT_BASELINE = STATUS_H + xg.LOGICAL_H + 15
BLACK, WHITE = 0x000000, 0xFFFFFF

KEY_PRESS, KEY_RELEASE = 2, 3
BUTTON_PRESS, BUTTON_RELEASE, MOTION_NOTIFY = 4, 5, 6
EXPOSE, CLIENT_MESSAGE = 12, 33
BUTTON1_MASK = 1 << 8

# X11 protocol event layouts (Xlib stable ABI).
class _XKeyEvent(ctypes.Structure):
    _fields_ = [
        ("type", ctypes.c_int), ("serial", ctypes.c_ulong),
        ("send_event", ctypes.c_int), ("display", ctypes.c_void_p),
        ("window", ctypes.c_ulong), ("root", ctypes.c_ulong),
        ("subwindow", ctypes.c_ulong), ("time", ctypes.c_ulong),
        ("x", ctypes.c_int), ("y", ctypes.c_int),
        ("x_root", ctypes.c_int), ("y_root", ctypes.c_int),
        ("state", ctypes.c_uint), ("keycode", ctypes.c_uint),
        ("same_screen", ctypes.c_int),
    ]


class _XButtonEvent(ctypes.Structure):
    _fields_ = [
        ("type", ctypes.c_int), ("serial", ctypes.c_ulong),
        ("send_event", ctypes.c_int), ("display", ctypes.c_void_p),
        ("window", ctypes.c_ulong), ("root", ctypes.c_ulong),
        ("subwindow", ctypes.c_ulong), ("time", ctypes.c_ulong),
        ("x", ctypes.c_int), ("y", ctypes.c_int),
        ("x_root", ctypes.c_int), ("y_root", ctypes.c_int),
        ("state", ctypes.c_uint), ("button", ctypes.c_uint),
        ("same_screen", ctypes.c_int),
    ]


class _XClientMessageEvent(ctypes.Structure):
    _fields_ = [
        ("type", ctypes.c_int), ("serial", ctypes.c_ulong),
        ("send_event", ctypes.c_int), ("display", ctypes.c_void_p),
        ("window", ctypes.c_ulong), ("message_type", ctypes.c_ulong),
        ("format", ctypes.c_int), ("data", ctypes.c_ulong * 5),
    ]


class _XSizeHints(ctypes.Structure):
    _fields_ = [
        ("flags", ctypes.c_long), ("x", ctypes.c_int), ("y", ctypes.c_int),
        ("width", ctypes.c_int), ("height", ctypes.c_int),
        ("min_width", ctypes.c_int), ("min_height", ctypes.c_int),
        ("max_width", ctypes.c_int), ("max_height", ctypes.c_int),
        ("width_inc", ctypes.c_int), ("height_inc", ctypes.c_int),
        ("min_aspect_x", ctypes.c_int), ("min_aspect_y", ctypes.c_int),
        ("max_aspect_x", ctypes.c_int), ("max_aspect_y", ctypes.c_int),
        ("base_width", ctypes.c_int), ("base_height", ctypes.c_int),
        ("win_gravity", ctypes.c_int),
    ]


class _XFontStructHead(ctypes.Structure):
    _fields_ = [("ext_data", ctypes.c_void_p), ("fid", ctypes.c_ulong)]


class X11Window:
    """Minimal X11 window with a 24/32-bit PutImage surface and core-font text."""

    def __init__(self, title: str, width: int, height: int):
        libname = ctypes.util.find_library("X11") or "libX11.so.6"
        try:
            lib = ctypes.cdll.LoadLibrary(libname)
        except OSError as exc:
            raise RuntimeError(f"cannot load libX11 ({libname}): {exc}")
        self.lib = lib
        c_void_p, c_int, c_uint, c_ulong = (
            ctypes.c_void_p, ctypes.c_int, ctypes.c_uint, ctypes.c_ulong)
        lib.XOpenDisplay.argtypes = [ctypes.c_char_p]
        lib.XOpenDisplay.restype = c_void_p
        lib.XDefaultScreen.argtypes = [c_void_p]
        lib.XDefaultScreen.restype = c_int
        lib.XDefaultRootWindow.argtypes = [c_void_p]
        lib.XDefaultRootWindow.restype = c_ulong
        lib.XCreateSimpleWindow.argtypes = [
            c_void_p, c_ulong, c_int, c_int, c_uint, c_uint, c_uint, c_ulong, c_ulong]
        lib.XCreateSimpleWindow.restype = c_ulong
        lib.XStoreName.argtypes = [c_void_p, c_ulong, ctypes.c_char_p]
        lib.XSelectInput.argtypes = [c_void_p, c_ulong, ctypes.c_long]
        lib.XMapWindow.argtypes = [c_void_p, c_ulong]
        lib.XFlush.argtypes = [c_void_p]
        lib.XSync.argtypes = [c_void_p, c_int]
        lib.XNextEvent.argtypes = [c_void_p, c_void_p]
        lib.XPending.argtypes = [c_void_p]
        lib.XPending.restype = c_int
        lib.XConnectionNumber.argtypes = [c_void_p]
        lib.XConnectionNumber.restype = c_int
        lib.XLookupKeysym.argtypes = [c_void_p, c_int]
        lib.XLookupKeysym.restype = c_ulong
        lib.XKeysymToString.argtypes = [c_ulong]
        lib.XKeysymToString.restype = ctypes.c_char_p
        lib.XInternAtom.argtypes = [c_void_p, ctypes.c_char_p, c_int]
        lib.XInternAtom.restype = c_ulong
        lib.XSetWMProtocols.argtypes = [c_void_p, c_ulong, ctypes.POINTER(c_ulong), c_int]
        lib.XSetWMNormalHints.argtypes = [c_void_p, c_ulong, ctypes.POINTER(_XSizeHints)]
        lib.XCreateGC.argtypes = [c_void_p, c_ulong, c_ulong, c_void_p]
        lib.XCreateGC.restype = c_void_p
        lib.XSetForeground.argtypes = [c_void_p, c_void_p, c_ulong]
        lib.XSetBackground.argtypes = [c_void_p, c_void_p, c_ulong]
        lib.XSetFont.argtypes = [c_void_p, c_void_p, c_ulong]
        lib.XLoadQueryFont.argtypes = [c_void_p, ctypes.c_char_p]
        lib.XLoadQueryFont.restype = c_void_p
        lib.XCreateImage.argtypes = [
            c_void_p, c_void_p, c_uint, c_int, c_int,
            ctypes.c_char_p, c_uint, c_uint, c_int, c_int]
        lib.XCreateImage.restype = c_void_p
        lib.XPutImage.argtypes = [
            c_void_p, c_ulong, c_void_p, c_void_p,
            c_int, c_int, c_int, c_int, c_uint, c_uint]
        lib.XFillRectangle.argtypes = [
            c_void_p, c_ulong, c_void_p, c_int, c_int, c_uint, c_uint]
        lib.XDrawRectangle.argtypes = [
            c_void_p, c_ulong, c_void_p, c_int, c_int, c_uint, c_uint]
        lib.XDrawString.argtypes = [
            c_void_p, c_ulong, c_void_p, c_int, c_int, ctypes.c_char_p, c_int]
        lib.XDefaultVisual.argtypes = [c_void_p, c_int]
        lib.XDefaultVisual.restype = c_void_p
        lib.XDefaultDepth.argtypes = [c_void_p, c_int]
        lib.XDefaultDepth.restype = c_uint
        lib.XkbSetDetectableAutoRepeat.argtypes = [c_void_p, c_int, c_void_p]

        self.display = lib.XOpenDisplay(None)
        if not self.display:
            raise RuntimeError(
                "cannot open the X display (DISPLAY is not set/not running)")
        self.width, self.height = width, height
        self.screen = lib.XDefaultScreen(self.display)
        self.root = lib.XDefaultRootWindow(self.display)
        self.depth = lib.XDefaultDepth(self.display, self.screen)
        self.visual = lib.XDefaultVisual(self.display, self.screen)
        self.window = lib.XCreateSimpleWindow(
            self.display, self.root, 60, 40, width, height, 1, BLACK, WHITE)
        lib.XStoreName(self.display, self.window, title.encode()[:200])
        # KeyPress | KeyRelease | ButtonPress | ButtonRelease | PointerMotion | Expose
        lib.XSelectInput(self.display, self.window,
                         1 | 2 | 4 | 8 | 64 | (1 << 15))
        hints = _XSizeHints()
        hints.flags = 16 | 32
        hints.min_width = hints.max_width = width
        hints.min_height = hints.max_height = height
        lib.XSetWMNormalHints(self.display, self.window, ctypes.byref(hints))
        self.wm_delete = lib.XInternAtom(self.display, b"WM_DELETE_WINDOW", 0)
        atom = c_ulong(self.wm_delete)
        lib.XSetWMProtocols(self.display, self.window, ctypes.byref(atom), 1)
        lib.XMapWindow(self.display, self.window)
        lib.XSync(self.display, 0)

        self.gc = lib.XCreateGC(self.display, self.window, 0, None)
        font = lib.XLoadQueryFont(self.display, b"fixed")
        self.has_text = bool(font)
        if font:
            fid = ctypes.cast(font, ctypes.POINTER(_XFontStructHead)).contents.fid
            lib.XSetFont(self.display, self.gc, fid)
        try:
            lib.XkbSetDetectableAutoRepeat(self.display, 1, None)
        except AttributeError:
            pass
        self._image = None
        self._image_size = (0, 0)
        self._buf = None
        self._ev = ctypes.create_string_buffer(256)

    def fd(self) -> int:
        return self.lib.XConnectionNumber(self.display)

    def pump(self, timeout: float) -> list[dict]:
        if not self.lib.XPending(self.display):
            try:
                ready, _, _ = select.select([self.fd()], [], [], timeout)
            except InterruptedError:
                return []
            if not ready:
                return []
        events = []
        while self.lib.XPending(self.display):
            self.lib.XNextEvent(self.display, ctypes.byref(self._ev))
            kind = ctypes.cast(self._ev, ctypes.POINTER(ctypes.c_int)).contents.value
            if kind in (KEY_PRESS, KEY_RELEASE):
                ev = ctypes.cast(self._ev, ctypes.POINTER(_XKeyEvent)).contents
                keysym = self.lib.XLookupKeysym(ctypes.byref(ev), 0)
                name = self.lib.XKeysymToString(keysym)
                events.append({
                    "kind": "key_press" if kind == KEY_PRESS else "key_release",
                    "name": name.decode() if name else "",
                })
            elif kind in (BUTTON_PRESS, BUTTON_RELEASE, MOTION_NOTIFY):
                ev = ctypes.cast(self._ev, ctypes.POINTER(_XButtonEvent)).contents
                if kind == BUTTON_PRESS:
                    events.append({"kind": "button_press", "x": ev.x, "y": ev.y,
                                   "button": ev.button})
                elif kind == BUTTON_RELEASE:
                    events.append({"kind": "button_release", "x": ev.x, "y": ev.y,
                                   "button": ev.button})
                else:
                    events.append({"kind": "motion", "x": ev.x, "y": ev.y})
            elif kind == CLIENT_MESSAGE:
                ev = ctypes.cast(self._ev, ctypes.POINTER(_XClientMessageEvent)).contents
                if ev.data[0] == self.wm_delete:
                    events.append({"kind": "close"})
            elif kind == EXPOSE:
                events.append({"kind": "expose"})
        return events

    def _ensure_image(self, width: int, height: int):
        if self._image is not None and self._image_size == (width, height):
            return
        self._image_size = (width, height)
        stride = width * 4
        self._buf = ctypes.create_string_buffer(stride * height)
        self._image = self.lib.XCreateImage(
            self.display, self.visual, self.depth, 2, 0,
            self._buf, width, height, 32, stride)

    def put_rgb(self, data: bytes, width: int, height: int, origin_y: int = 0):
        """Blit a little-endian 0x00RRGGBB (4 bytes/pixel) image."""
        stride = width * 4
        if len(data) != stride * height:
            raise ValueError("rgb buffer has the wrong size")
        self._ensure_image(width, height)
        ctypes.memmove(self._buf, data, len(data))
        self.lib.XPutImage(self.display, self.window, self.gc, self._image,
                           0, 0, 0, origin_y, width, height)
        self.lib.XFlush(self.display)

    def fill_rect(self, x: int, y: int, w: int, h: int, color: int):
        self.lib.XSetForeground(self.display, self.gc, color)
        self.lib.XFillRectangle(self.display, self.window, self.gc, x, y, w, h)

    def text(self, x: int, y: int, text: str, color: int = BLACK):
        if not self.has_text:
            return
        self.lib.XSetForeground(self.display, self.gc, color)
        data = _latin(text)[:90].encode("latin-1", "replace")
        self.lib.XDrawString(self.display, self.window, self.gc, x, y, data, len(data))
        self.lib.XFlush(self.display)

    def close(self):
        try:
            self.lib.XFlush(self.display)
        except Exception:
            pass


def _latin(text: str) -> str:
    return "".join(ch if 32 <= ord(ch) < 127 else "?" for ch in text)


_PACK: tuple[bytes, ...] = tuple(bytes((v, v, v, 0)) for v in (
    255, 170, 85, 0, 255, 255, 255, 255))


def frame_to_rgb(frame) -> bytes:
    """Rotate/compose an X4PN frame into the upright 480x800 RGB buffer."""
    levels = xg.frame_levels_rows(frame)  # raw panel: 480 rows x 800 columns
    w, h = xg.LOGICAL_W, xg.LOGICAL_H
    src_h = len(levels)
    out = bytearray(w * h * 4)
    # logical portrait (x, y) -> raw (px=y, py=src_h-1-x)
    for x in range(w):
        raw_row = levels[src_h - 1 - x] if 0 <= src_h - 1 - x < src_h else bytes([0]) * h
        base = x * 4
        step = w * 4
        for y in range(h):
            level = raw_row[y] if y < len(raw_row) else 0
            out[base + y * step:base + y * step + 4] = _PACK[level]
    return bytes(out)


class X11App:
    def __init__(self, args):
        self.args = args
        self.out_dir = xg.repo_path(args.out).resolve()
        self.out_dir.mkdir(parents=True, exist_ok=True)
        self.frame_path = self.out_dir / "frame.bin"
        self.reader = xg.FrameStream(self.frame_path)
        self.fw_source = args.fw_source
        self.fw_dir = None
        if args.firmware:
            self.fw_dir = xg.repo_path(args.firmware).parent
        elif args.fw_dir:
            self.fw_dir = xg.repo_path(args.fw_dir)
        self.active_fw_dir = None
        self.proc = None
        self._boot_log_fh = None
        self._boot_log_path = self.out_dir / "gui-boot.log"
        self.boot_started = 0.0
        self.touch_sock = self.out_dir / "touch.sock"
        self.keys_sock = self.out_dir / "keys.sock"
        self.frames_seen = 0
        self.last_frame_at = 0.0
        self.current_frame = None
        self.message = ""
        self.quitting = False
        self.held_buttons: set[str] = set()
        self.gesture_sock = None
        self.gesture_down = False
        self.gesture_moved = False
        self.gesture_start = (0, 0)
        self.gesture_last_sent = (0, 0)
        self.gesture_press_at = 0.0
        self.gesture_last_move_at = 0.0
        self._last_status_at = 0.0
        self._status_text = ""
        self.win = None

    def selected_fw_dir(self):
        if self.fw_dir is not None:
            return self.fw_dir
        if self.fw_source == "pio":
            return xg.DEFAULT_PIO_FW
        if self.fw_source == "snapshot":
            return xg.DEFAULT_SNAPSHOT_FW
        env_fw = os.environ.get("X4PRO_FW_DIR")
        if env_fw:
            return xg.repo_path(env_fw)
        snapshot = self.out_dir / "fw"
        if (snapshot / "firmware.bin").is_file():
            return snapshot
        if (xg.DEFAULT_PIO_FW / "firmware.bin").is_file():
            return xg.DEFAULT_PIO_FW
        return None

    def launch_qemu(self) -> None:
        self.reader.reset()
        self.current_frame = None
        self.frames_seen = 0
        self.last_frame_at = 0.0
        self.out_dir.mkdir(parents=True, exist_ok=True)
        fw_dir = self.selected_fw_dir()
        if fw_dir is None:
            self.message = "no firmware: build with .venv/bin/pio run -e x4pro or pass --fw-dir"
            return
        missing = [n for n in ("bootloader.bin", "partitions.bin", "firmware.bin")
                   if not (fw_dir / n).is_file()]
        if missing:
            self.message = f"cannot boot {xg.display_path(fw_dir)}: missing {', '.join(missing)}"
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
        env["X4PRO_TOUCH_SOCK"] = str(self.touch_sock)
        env["X4PRO_KEYS_SOCK"] = str(self.keys_sock)
        try:
            log_fh = self._boot_log_path.open("wb")
        except OSError as exc:
            self.message = f"cannot open boot log: {exc}"
            return
        try:
            proc = subprocess.Popen(
                ["bash", str(xg.BOOT_SCRIPT), str(xg.BOOT_SECONDS)],
                cwd=str(xg.ROOT), env=env, stdin=subprocess.DEVNULL,
                stdout=log_fh, stderr=subprocess.STDOUT, start_new_session=True)
        except OSError as exc:
            log_fh.close()
            self.message = f"cannot start QEMU: {exc}"
            return
        self._boot_log_fh = log_fh
        self.proc = proc
        self.active_fw_dir = fw_dir
        self.boot_started = time.monotonic()
        self.message = "starting QEMU..."
        self.win.fill_rect(0, STATUS_H, WIN_W, xg.LOGICAL_H, WHITE)
        self.win.text(14, STATUS_H + 24, "starting QEMU...")

    def _close_boot_log(self):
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
                lines = [l.strip() for l in fh.read().decode("utf-8", "replace").splitlines() if l.strip()]
            for line in reversed(lines):
                if not line.startswith("help:"):
                    return line[:80]
        except OSError:
            pass
        return ""

    def stop_qemu(self):
        proc = self.proc
        self.proc = None
        if proc is not None and proc.poll() is None:
            descendants = xg._descendant_pids(proc.pid)
            targets = list(reversed(descendants)) + [proc.pid]
            try:
                os.killpg(proc.pid, signal.SIGTERM)
            except OSError:
                pass
            xg._signal_pids(targets, signal.SIGTERM)
            try:
                proc.terminate()
            except OSError:
                pass
            deadline = time.monotonic() + 1.0
            while time.monotonic() < deadline:
                if proc.poll() is not None and not any(xg._pid_alive(p) for p in descendants):
                    break
                time.sleep(0.05)
            survivors = [p for p in targets if xg._pid_alive(p)]
            for p in list(survivors):
                survivors.extend(q for q in xg._descendant_pids(p) if q not in survivors)
            if proc.poll() is None or survivors:
                try:
                    os.killpg(proc.pid, signal.SIGKILL)
                except OSError:
                    pass
                xg._signal_pids(sorted(survivors, reverse=True), signal.SIGKILL)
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
        for sock in (self.touch_sock, self.keys_sock):
            try:
                sock.unlink(missing_ok=True)
            except OSError:
                pass

    def restart(self):
        self.release_inputs()
        self.stop_qemu()
        self.reader.reset()
        self.current_frame = None
        self.frames_seen = 0
        self.message = ""
        self.launch_qemu()

    # -- input -------------------------------------------------------------- #
    def _send_keys(self, char: str) -> bool:
        ok = xg.send_bytes(self.keys_sock, char.encode("ascii"), 0.12)
        if not ok:
            self.message = "keys socket not ready"
        return ok

    def key_down(self, button: str):
        if button in self.held_buttons:
            return
        if self.proc is None or self.proc.poll() is not None:
            self.message = "QEMU is not running"
            return
        if self._send_keys(xg.KEY_CHARS[button]):
            self.held_buttons.add(button)
            self.message = ""

    def key_up(self, button: str):
        if button not in self.held_buttons:
            return
        self._send_keys(xg.KEY_CHARS[button].upper())
        self.held_buttons.discard(button)

    def tap_key(self, button: str):
        self.key_down(button)
        if button in self.held_buttons:
            deadline = time.monotonic() + 0.08
            while button in self.held_buttons and time.monotonic() < deadline:
                self.pump_events(0.01)
            self.key_up(button)

    def tap_home(self):
        if self.proc is None or self.proc.poll() is not None:
            self.message = "QEMU is not running"
            return
        if xg.send_line(self.touch_sock, "home-tap 80", 0.15):
            self.message = ""
        else:
            self.message = "touch socket not ready"

    def _close_gesture_socket(self, release: bool = False):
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
        self.gesture_down = False
        self.gesture_moved = False
        self.gesture_last_sent = (0, 0)
        self.gesture_last_move_at = 0.0

    def _gesture_send(self, line: str) -> bool:
        sock = self.gesture_sock
        if sock is None:
            return False
        try:
            sock.sendall((line + "\n").encode("ascii"))
            return True
        except OSError:
            self._close_gesture_socket(False)
            self.message = "touch socket write failed"
            return False

    def _panel_point(self, x: int, y: int):
        cy = y - STATUS_H
        if x < 0 or x >= WIN_W or cy < 0 or cy >= xg.LOGICAL_H:
            return None
        return xg.clamp(x, 0, xg.LOGICAL_W - 1), xg.clamp(cy, 0, xg.LOGICAL_H - 1)

    def on_mouse_press(self, x: int, y: int, button: int):
        if button != 1:
            return
        if self.proc is None or self.proc.poll() is not None:
            self.message = "QEMU is not running"
            return
        pt = self._panel_point(x, y)
        if pt is None:
            return
        self._close_gesture_socket(False)
        self.gesture_down = True
        self.gesture_moved = False
        self.gesture_start = pt
        self.gesture_last_sent = pt
        self.gesture_press_at = time.monotonic()
        self.gesture_last_move_at = 0.0

    def on_mouse_motion(self, x: int, y: int):
        if not self.gesture_down:
            return
        pt = self._panel_point(x, y)
        if pt is None:
            return
        lx, ly = pt
        sx, sy = self.gesture_start
        if not self.gesture_moved:
            if max(abs(lx - sx), abs(ly - sy)) < xg.DRAG_THRESHOLD_PX:
                return
            try:
                self.gesture_sock = xg.connect_unix(self.touch_sock, 0.2)
                self._gesture_send(f"down {sx} {sy}")
            except OSError:
                self.message = "touch socket not ready"
                self.gesture_down = False
                return
            self.gesture_moved = True
        else:
            now = time.monotonic()
            plx, ply = self.gesture_last_sent
            if max(abs(lx - plx), abs(ly - ply)) < 2:
                return
            if now - self.gesture_last_move_at < xg.MOVE_MIN_INTERVAL_S:
                return
        if self._gesture_send(f"move {lx} {ly}"):
            self.gesture_last_sent = (lx, ly)
            self.gesture_last_move_at = time.monotonic()

    def on_mouse_release(self, x: int, y: int, button: int):
        if button != 1 or not self.gesture_down:
            return
        pt = self._panel_point(x, y)
        if pt is None:
            self._close_gesture_socket(True)
            return
        lx, ly = pt
        duration = time.monotonic() - self.gesture_press_at
        if not self.gesture_moved:
            if self.gesture_sock is not None:
                self._gesture_send(f"tap {lx} {ly} 80")
            else:
                if not xg.send_line(self.touch_sock, f"tap {lx} {ly} {max(80, int(duration * 1000))}", 0.15):
                    self.message = "touch socket not ready"
            self._close_gesture_socket(False)
        else:
            if (lx, ly) != self.gesture_last_sent:
                self._gesture_send(f"move {lx} {ly}")
            self._gesture_send("up")
            self._close_gesture_socket(False)

    def release_inputs(self):
        for button in list(self.held_buttons):
            xg.send_bytes(self.keys_sock, xg.KEY_CHARS[button].upper().encode("ascii"), 0.12)
        self.held_buttons.clear()
        self._close_gesture_socket(True)

    # -- drawing ------------------------------------------------------------ #
    def render_status(self):
        if self.win is None:
            return
        parts = []
        if self.active_fw_dir is not None:
            parts.append(xg.display_path(self.active_fw_dir / "firmware.bin")[:34])
        else:
            parts.append(self.fw_source)
        parts.append(f"frames {self.frames_seen}")
        if self.last_frame_at:
            parts.append(f"frame {time.monotonic() - self.last_frame_at:.1f}s")
        if self.proc is not None and self.proc.poll() is None:
            parts.append(f"QEMU up {time.monotonic() - self.boot_started:.1f}s")
        else:
            parts.append("QEMU stopped")
        if self.held_buttons:
            parts.append("keys:" + ",".join(sorted(self.held_buttons)))
        if self.message:
            parts.append(self.message)
        line = " | ".join(parts)
        if line == self._status_text:
            return
        self._status_text = line
        self.win.fill_rect(0, 0, WIN_W, STATUS_H, WHITE)
        self.win.text(6, STATUS_BASELINE, line)
        self.win.fill_rect(0, STATUS_H + xg.LOGICAL_H, WIN_W, HINT_H, WHITE)
        self.win.text(6, HINT_BASELINE,
                      "Click=tap Drag=swipe | Up/Down keys, P=Power H=Home R=restart F12=PNG Q=quit")
        self._last_status_at = time.monotonic()

    def redraw_panel(self):
        if self.win is None:
            return
        self.win.fill_rect(0, STATUS_H, WIN_W, xg.LOGICAL_H, WHITE)
        if self.current_frame is None:
            self.win.text(14, STATUS_H + 24, "waiting for QEMU panel frames...")
        else:
            try:
                rgb = frame_to_rgb(self.current_frame)
                self.win.put_rgb(rgb, xg.LOGICAL_W, xg.LOGICAL_H, STATUS_H)
            except Exception as exc:
                self.message = f"cannot display frame: {exc}"
        self.render_status()

    def take_screenshot(self):
        if self.current_frame is None:
            self.message = "no frame yet"
            return
        path = xg.repo_path(self.args.screenshot) if self.args.screenshot else self.out_dir / "gui-frame.png"
        try:
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(xg.render_frame_png(self.current_frame, xg.LOGICAL_W, xg.LOGICAL_H))
            self.message = f"screenshot: {xg.display_path(path)}"
            print(f"screenshot: {path}", flush=True)
        except Exception as exc:
            self.message = f"screenshot failed: {exc}"

    def handle_event(self, ev):
        kind = ev["kind"]
        if kind == "close":
            self.quitting = True
        elif kind == "expose":
            self.redraw_panel()
        elif kind == "key_press":
            name = ev["name"]
            if name in ("q", "Q"):
                self.quitting = True
            elif name in ("r", "R"):
                self.restart()
            elif name == "F12":
                self.take_screenshot()
            elif name in ("h", "H"):
                self.tap_home()
            else:
                button = xg.KEYSYM_TO_BUTTON.get(name)
                if button:
                    self.key_down(button)
        elif kind == "key_release":
            button = xg.KEYSYM_TO_BUTTON.get(ev["name"])
            if button:
                self.key_up(button)
        elif kind == "button_press":
            self.on_mouse_press(ev["x"], ev["y"], ev["button"])
        elif kind == "button_release":
            self.on_mouse_release(ev["x"], ev["y"], ev["button"])
        elif kind == "motion":
            self.on_mouse_motion(ev["x"], ev["y"])

    def pump_events(self, timeout: float) -> None:
        for ev in self.win.pump(timeout):
            self.handle_event(ev)

    def run(self) -> int:
        self.win.fill_rect(0, 0, WIN_W, WIN_H, WHITE)
        self.render_status()
        self.launch_qemu()
        while not self.quitting:
            self.pump_events(0.02)
            if self.proc is not None:
                rc = self.proc.poll()
                if rc is not None:
                    self.proc = None
                    self._close_boot_log()
                    self._close_gesture_socket(False)
                    self.held_buttons.clear()
                    tail = self._boot_log_tail()
                    self.message = f"QEMU exited (rc={rc}); press R to restart"
                    if tail:
                        self.message += f": {tail}"
            try:
                frames = self.reader.poll()
            except Exception as exc:
                self.message = f"frame dump error: {exc}"
                self.reader.reset()
                frames = []
            if frames:
                self.current_frame = frames[-1]
                self.frames_seen = self.reader.frames_seen
                self.last_frame_at = time.monotonic()
                self.message = ""
                self.redraw_panel()
            if time.monotonic() - self._last_status_at > 0.1:
                self.render_status()
        self.release_inputs()
        self.stop_qemu()
        self.reader.close()
        if self.win is not None:
            self.win.close()
        return 0


def parse_args(argv: list[str]):
    args = xg.parse_args(argv)
    return args


def main(argv: list[str]) -> int:
    args = parse_args(argv)
    try:
        win = X11Window("X4 Pro QEMU — Inkwell", WIN_W, WIN_H)
    except RuntimeError as exc:
        print(f"x4pro-gui-x11.py: {exc}", file=sys.stderr)
        return 2
    app = X11App(args)
    app.win = win
    try:
        return app.run()
    except KeyboardInterrupt:
        app.quitting = True
        app.release_inputs()
        app.stop_qemu()
        return 130


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
