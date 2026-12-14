#!/bin/sh
# Local virtual environment only: no system-wide pip or desktop setting changes.
set -eu
cd -P -- "$(dirname -- "$0")"
if [ "$(uname -s)" != Linux ] || [ "$(uname -m)" != aarch64 ]; then
    echo "For 64-bit Raspberry Pi OS only. See README for other desktops." >&2
    exit 2
fi
python3 -c 'import sys; sys.exit(0 if sys.version_info >= (3, 11) else "Use Python 3.11 or newer")'
if [ ! -x .venv/bin/python ]; then
    python3 -m venv .venv
fi
py=.venv/bin/python
if [ -d vendor/arm64 ]; then
    client=flet-linux-debian12-light-arm64.tar.gz
    hash=fea67eb0a3b91f02c1d532f6ac5948e169b8d385ca0a1d7c0f9776fc3179ff45
    (cd vendor/arm64 && sha256sum -c --quiet SHA256SUMS && printf '%s  %s\n' "$hash" "$client" | sha256sum -c -)
    "$py" -m pip install --no-index --disable-pip-version-check --only-binary=:all: \
        --find-links vendor/arm64/wheels -r requirements.txt
    mkdir -p .venv/rsx-1.1.4
    tar -xzf "vendor/arm64/$client" --no-same-owner -C .venv/rsx-1.1.4
    view=".venv/rsx-1.1.4/flet"
else
    "$py" -m pip install -r requirements.txt
    "$py" -c 'import flet_desktop; flet_desktop.ensure_client_cached()'
    view=$("$py" -c 'import flet_desktop; print(flet_desktop.ensure_client_cached() / "flet")')
fi
"$py" -m pip check
"$py" -c 'import flet, flet_desktop, serial, screeninfo; print("Python desktop modules available")'
if [ ! -x "$view/flet" ]; then
    echo "Flet client unavailable: $view/flet" >&2
    exit 1
fi
missing=$(ldd "$view/flet" 2>&1 | grep "not found" || true)
if [ -n "$missing" ]; then
    printf 'Missing desktop libraries:\n%s\n' "$missing" >&2
    exit 1
fi
echo 'Ready. In the graphical desktop run: sh run.sh --smoke --windowed'
