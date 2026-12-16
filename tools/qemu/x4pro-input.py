#!/usr/bin/env python3
"""Inject touch, Home or button events into the Xteink X4 Pro QEMU model.

The ESP32-S3 X4 Pro machine exposes two chardevs:

  touch  GT911 I2C model, line based (serve a Unix socket at build/qemu/x4pro/touch.sock):
           down X Y, move X Y, up, tap X Y [ms], home, home-up, home-tap [ms]
  keys   xteink-buttons model, single characters (build/qemu/x4pro/keys.sock):
           u/U up, d/D down, p/P power, b/B back, c/C confirm, l/L left, r/R right

Heavy lifting (turning a swipe into down/move/up with timing) is done here; the
device side is a thin, literal model. Coordinates are written to the GT911
report as-is; the firmware decides how its controller coordinates map to the
panel. Start QEMU with tools/qemu/x4pro-boot.sh.

Examples:

  tools/qemu/x4pro-input.py --socket build/qemu/x4pro/touch.sock touch tap 240 380
  tools/qemu/x4pro-input.py --socket build/qemu/x4pro/touch.sock touch swipe 240 380 240 200
  tools/qemu/x4pro-input.py --socket build/qemu/x4pro/touch.sock touch home
  tools/qemu/x4pro-input.py --socket build/qemu/x4pro/keys.sock key tap up
  tools/qemu/x4pro-input.py --socket build/qemu/x4pro/keys.sock key double power

A touch scenario can be sent over one connection using "touch script": each
line is a GT911 command; blank lines and # comments are ignored, and a line
"sleep 0.2" waits before continuing. Sequential invocations also work (the
socket accepts the next client after the previous one disconnects); a script is
convenient for multi-step scenarios and keeps their timing in one connection.

Exit status is 0 on delivery, 2 for a malformed command or a socket that never
appeared.
"""
from __future__ import annotations

import argparse
import socket
import sys
import time
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[2]
DEFAULT_OUT = REPO_ROOT / "build" / "qemu" / "x4pro"

KEY_CHARS = {
    "back": "b",
    "confirm": "c",
    "left": "l",
    "right": "r",
    "up": "u",
    "down": "d",
    "power": "p",
}


def coord(text: str) -> int:
    try:
        value = int(text, 0)
    except ValueError as exc:
        raise argparse.ArgumentTypeError(f"not an integer: {text!r}") from exc
    if not 0 <= value <= 0xFFFF:
        raise argparse.ArgumentTypeError("coordinate must be in 0..65535")
    return value


def milliseconds(text: str) -> int:
    try:
        value = int(text, 10)
    except ValueError as exc:
        raise argparse.ArgumentTypeError(f"not an integer: {text!r}") from exc
    if value < 0:
        raise argparse.ArgumentTypeError("duration must be >= 0 ms")
    return value


def positive_int(text: str) -> int:
    try:
        value = int(text, 10)
    except ValueError as exc:
        raise argparse.ArgumentTypeError(f"not an integer: {text!r}") from exc
    if value < 1:
        raise argparse.ArgumentTypeError("must be >= 1")
    return value


def connect_socket(path: str, wait_seconds: float) -> socket.socket:
    deadline = time.monotonic() + max(0.0, wait_seconds)
    last_error: OSError | None = None
    while True:
        sock = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        try:
            sock.connect(path)
            return sock
        except OSError as exc:
            last_error = exc
            sock.close()
        if time.monotonic() >= deadline:
            raise SystemExit(
                f"cannot connect to {path}: {last_error} "
                f"(start tools/qemu/x4pro-boot.sh or raise --wait)"
            )
        time.sleep(0.1)


def send_line(sock: socket.socket, line: str, delay_ms: int = 0) -> None:
    sock.sendall((line + "\n").encode("ascii"))
    if delay_ms:
        time.sleep(delay_ms / 1000.0)


def send_touch(args: argparse.Namespace) -> None:
    if args.action == "tap":
        sock = connect_socket(args.socket, args.wait)
        try:
            send_line(sock, f"tap {args.x} {args.y} {args.ms}")
        finally:
            sock.close()
        return

    if args.action in ("down", "move"):
        sock = connect_socket(args.socket, args.wait)
        try:
            send_line(sock, f"{args.action} {args.x} {args.y}")
        finally:
            sock.close()
        return

    if args.action == "up":
        sock = connect_socket(args.socket, args.wait)
        try:
            send_line(sock, "up")
        finally:
            sock.close()
        return

    if args.action == "home":
        commands = ["home"]
    elif args.action == "home-up":
        commands = ["home-up"]
    elif args.action == "home-tap":
        commands = [f"home-tap {args.ms}"]
    elif args.action == "swipe":
        sock = connect_socket(args.socket, args.wait)
        released = False
        try:
            send_line(sock, f"down {args.x1} {args.y1}")
            time.sleep(args.hold_ms / 1000.0)
            for step in range(1, args.steps + 1):
                ratio = step / args.steps
                x = round(args.x1 + (args.x2 - args.x1) * ratio)
                y = round(args.y1 + (args.y2 - args.y1) * ratio)
                send_line(sock, f"move {x} {y}", args.delay_ms)
            send_line(sock, "up")
            released = True
        finally:
            if not released:
                try:
                    send_line(sock, "up")
                except OSError:
                    pass
            sock.close()
        return
    else:
        raise SystemExit(f"unknown touch action: {args.action}")

    sock = connect_socket(args.socket, args.wait)
    try:
        for command in commands:
            send_line(sock, command)
    finally:
        sock.close()


def send_keys(args: argparse.Namespace) -> None:
    char = KEY_CHARS[args.key]
    sock = connect_socket(args.socket, args.wait)
    try:
        if args.action == "press":
            sock.sendall(char.encode("ascii"))
        elif args.action == "release":
            sock.sendall(char.upper().encode("ascii"))
        elif args.action == "tap":
            sock.sendall(char.encode("ascii"))
            time.sleep(args.ms / 1000.0)
            sock.sendall(char.upper().encode("ascii"))
        elif args.action == "double":
            for index in range(2):
                sock.sendall(char.encode("ascii"))
                time.sleep(args.ms / 1000.0)
                sock.sendall(char.upper().encode("ascii"))
                if index == 0:
                    time.sleep(args.gap_ms / 1000.0)
        else:
            raise SystemExit(f"unknown key action: {args.action}")
    except OSError:
        # A disconnect mid-tap must not leave the line low forever.
        if args.action in ("tap", "double"):
            try:
                sock.sendall(char.upper().encode("ascii"))
            except OSError:
                pass
        raise
    finally:
        sock.close()


def send_script(args: argparse.Namespace) -> None:
    if args.file == "-":
        lines = sys.stdin.read().splitlines()
    else:
        try:
            lines = Path(args.file).read_text(encoding="utf-8").splitlines()
        except OSError as exc:
            raise SystemExit(f"cannot read {args.file}: {exc}") from exc

    sock = connect_socket(args.socket, args.wait)
    try:
        for raw in lines:
            line = raw.strip()
            if not line or line.startswith("#"):
                continue
            if line.startswith("sleep "):
                try:
                    time.sleep(float(line.split(None, 1)[1]))
                except ValueError as exc:
                    raise SystemExit(f"bad sleep line: {raw!r}") from exc
                continue
            send_line(sock, line)
    finally:
        sock.close()


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description=__doc__,
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    parser.add_argument(
        "--socket",
        "-s",
        help="QEMU chardev Unix socket (default: build/qemu/x4pro/touch.sock for "
        "touch, build/qemu/x4pro/keys.sock for key)",
    )
    parser.add_argument(
        "--wait",
        type=float,
        default=5.0,
        metavar="SECONDS",
        help="how long to wait for the socket to appear (default: 5)",
    )

    modes = parser.add_subparsers(dest="mode", required=True)

    touch = modes.add_parser("touch", help="inject GT911 touch / Home events")
    touch_actions = touch.add_subparsers(dest="action", required=True)

    tap = touch_actions.add_parser("tap", help="touch and release after MS")
    tap.add_argument("x", type=coord)
    tap.add_argument("y", type=coord)
    tap.add_argument("--ms", type=milliseconds, default=120)

    down = touch_actions.add_parser("down", help="put a finger down at X Y")
    down.add_argument("x", type=coord)
    down.add_argument("y", type=coord)

    move = touch_actions.add_parser("move", help="move a held finger to X Y")
    move.add_argument("x", type=coord)
    move.add_argument("y", type=coord)

    touch_actions.add_parser("up", help="lift the finger")

    touch_actions.add_parser("home", help="press the Home line")
    touch_actions.add_parser("home-up", help="release the Home line")
    home_tap = touch_actions.add_parser("home-tap", help="tap Home for MS")
    home_tap.add_argument("--ms", type=milliseconds, default=120)

    swipe = touch_actions.add_parser("swipe", help="drag from X1 Y1 to X2 Y2")
    swipe.add_argument("x1", type=coord)
    swipe.add_argument("y1", type=coord)
    swipe.add_argument("x2", type=coord)
    swipe.add_argument("y2", type=coord)
    swipe.add_argument("--steps", type=positive_int, default=8)
    swipe.add_argument("--delay-ms", type=milliseconds, default=15)
    swipe.add_argument("--hold-ms", type=milliseconds, default=30)

    script = touch_actions.add_parser(
        "script",
        help="send a multi-line touch scenario over one connection ('sleep 0.2' "
        "waits; # starts a comment; '-' reads stdin)",
    )
    script.add_argument("file")

    keys = modes.add_parser("key", help="inject xteink-buttons key events")
    key_actions = keys.add_subparsers(dest="action", required=True)
    for action in ("tap", "press", "release"):
        leaf = key_actions.add_parser(action, help=f"{action} a button")
        leaf.add_argument("key", choices=sorted(KEY_CHARS))
        if action == "tap":
            leaf.add_argument("--ms", type=milliseconds, default=80)
    double = key_actions.add_parser("double", help="two taps within the firmware double-click window")
    double.add_argument("key", choices=sorted(KEY_CHARS))
    double.add_argument("--ms", type=milliseconds, default=80)
    double.add_argument("--gap-ms", type=milliseconds, default=60)

    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    if args.socket is None:
        filename = "touch.sock" if args.mode == "touch" else "keys.sock"
        args.socket = str(DEFAULT_OUT / filename)

    if args.mode == "touch":
        if args.action == "script":
            send_script(args)
        else:
            send_touch(args)
    elif args.mode == "key":
        send_keys(args)
    else:  # pragma: no cover - argparse enforces the choices
        raise SystemExit(f"unknown mode: {args.mode}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
