#!/usr/bin/env bash
# Thin wrapper for the X4 Pro QEMU live window (tools/qemu/x4pro-gui.py).
set -euo pipefail
cd "$(dirname "$0")/../.."
if [ -x .venv/bin/python ]; then
  PY=.venv/bin/python
else
  PY=python3
fi
if "$PY" -c 'import tkinter' >/dev/null 2>&1; then
  exec "$PY" tools/qemu/x4pro-gui.py "$@"
fi
# No Tk runtime on this host: use the X11/ctypes window (same helpers/input).
exec "$PY" tools/qemu/x4pro-gui-x11.py "$@"
