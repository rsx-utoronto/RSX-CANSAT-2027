#!/bin/sh
# From the native distribution or a source checkout, regardless of working directory.
set -eu
cd -P -- "$(dirname -- "$0")"
if [ ! -x .venv/bin/python ]; then
    echo "First run: sh setup_pi.sh" >&2
    exit 1
fi
if [ -x .venv/rsx-1.1.4/flet/flet ]; then
    export FLET_VIEW_PATH="$PWD/.venv/rsx-1.1.4/flet"
fi
# On a Wayland desktop prefer XWayland for positioning. This affects this app only.
if [ -n "${WAYLAND_DISPLAY:-}" ] && [ -n "${DISPLAY:-}" ] && [ -z "${GDK_BACKEND:-}" ]; then
    export GDK_BACKEND=x11
elif [ -n "${WAYLAND_DISPLAY:-}" ] && [ -z "${DISPLAY:-}" ] && [ -z "${GDK_BACKEND:-}" ]; then
    export GDK_BACKEND=wayland
fi
exec .venv/bin/python -B src/main.py "$@"
