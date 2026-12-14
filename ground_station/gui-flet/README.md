# RSX Flightdesk · 2026 ground station

A new Python/Flet implementation of the 2026 station. One receiver and one recorder feed two native touchscreen windows. The separate static browser build uses the same flight model and dashboard for **read-only replay**. No Qt, WebView, web server or Internet connection is needed to operate the installed desktop station.

Start with a simulator flight. The normal launcher opens **disconnected** and never selects a physical port on its own.

## Quick start

**64-bit Raspberry Pi OS, desktop session.** Use Python 3.11+ with venv support. For the packaged ARM64 kit, extract the entire folder to a writable local directory, then:

```sh
cd gui-flet
sh setup_pi.sh
sh run.sh --list-displays
sh run.sh --smoke --windowed
sh run.sh --demo
```

The kit includes the Debian 12 ARM64 light client for Flet 1.1.4 and offline wheels for standard CPython 3.11–3.14. The installer verifies hashes and installs locally in `.venv`; it does not change system packages or desktop settings. In a source checkout **without** `vendor/arm64`, setup downloads dependencies instead. Provision Python, `python3-venv`, a graphical desktop with GTK 3, and Zenity for native file picking beforehand. Check the [Flet Linux requirements](https://flet.dev/docs/getting-started/installation/#linux). The kit is not an OS image.

**Windows package.** Extract the entire ZIP. Start `Demo.cmd` to rehearse, `Replay.cmd` to review a file, or `Flightdesk.exe` for the two disconnected station windows. Keep `config.toml`, `client` and `_internal` together. From a terminal, the executable accepts the same flags as the Python launcher.

**Windows from source** (PowerShell in this folder):

```powershell
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
.\.venv\Scripts\python.exe src/main.py --demo --windowed
```

**Other Linux desktops from source**:

```sh
python3 -m venv .venv
.venv/bin/python -m pip install -r requirements.txt
sh run.sh --demo --windowed
```

Source installs need network access for the first Flet desktop client download. Run the native app directly, **not** via `flet run`: each client needs its own local socket. The native entry point declines web-server and headless fallbacks. Never expose the operator as a web app.

## Working at the station

1. **Live data** stays on the flight. The header shows the source, latest phase, mission clock, received/sent counts and age of the last valid packet. A link reply does not clear a stale warning. A file error on either display means the recording needs attention.
2. **Operator → Connection**: refresh sources, choose a serial device or the built-in simulator, open, then check the link. The default is team **1011**, 57600 baud, 8-N-1. Configure the intended team and protocol before bench use.
3. **Calibration**: calibrate altitude for a normal simulator flight. For a pressure rehearsal you can instead select **Setup → ENABLE** before starting. The accelerometer, time-of-flight, magnetometer, gyroscope and next-step controls are separate.
4. **Mission**: start telemetry. Stop closes the current recording. Retrieving a flight log pauses commands between the log delimiters. Disconnect interrupts a stuck transfer. `--demo` opens SIM, calibrates altitude and starts telemetry for you.
5. **Setup**: choose computer UTC or GPS time, set a GPS centre and radius in metres, select flight control or run a pressure profile. ENABLE, then ACTIVATE. The pressure stream starts on the receiver's `SIM_START` reply at 1 Hz, repeats its last sample, and ends on DISABLE, stop, reset or disconnect. The default curve is synthetic; use `--profile path/to/file.txt` for a supplied flight profile.
6. **Devices**: select the servo and angle, DC input, camera or mechanism. Review the destination and exact message before confirming a movement. **Advanced** holds controller settings, forwarding, custom ASCII, CPU restart and a local data reset. Numeric fields open a keypad. The keyboard icon opens a touch keyboard for custom messages. Editing does not transmit.
7. The two logs have independent **Hold** and **Latest** controls, UTC stamps, repeat counts and error styling. TX describes a local write, not an acknowledgement. **Restart live view** in Connection replaces just the viewer; acquisition and history stay in the operator session. Closing either primary window ends the station. The optional orientation window can close independently.

### Inspect without pausing

- Tap a plot or its header to expand. Drag across a chart to snap to a packet; the cursor links all charts and the GPS marker. The header still reports the newest packet. Use the arrows to pan, +/− or a wheel to change the time span, and **Follow** to return to the latest readings. The default is 50 seconds of a 500-sample history.
- Battery uses independent volts (left) and milliamps (right), with one shared time axis. Missing values and skipped packet numbers break lines. Altitude includes phase markers. The three-axis plots distinguish linear acceleration, angular rate and angular acceleration.
- Drag or pinch the map. Use the crosshair or double tap to follow GPS; the target icon fits a requested radius. The trail stops at landing. Without tiles, the coordinate grid, scale, trail, target and coordinates remain available.
- Tap the horizon for the orientation model. Drag to orbit, double tap to reset. Auto uses the quaternion when available; the gyro estimate is an alternative, not an absolute heading. The speed vector uses GPS differences with transmitted velocity as fallback.
- **More telemetry** includes phase history, skipped steps, both cameras, controller, GPS, command echo, calibration and numeric channels. Narrow windows switch to a horizontally scrollable instrument strip. **Display** selects day, night or either high-contrast scheme. F11 toggles fullscreen; Escape leaves it.

### Configuration and recordings

`config.toml` paths are relative to that file. CLI paths are relative to the current shell directory. The two role defaults are 1600 × 900 (live) and 1920 × 540 (operator). The best resolution match wins among unused monitors. Set zero-based `monitor` indices under each window section to override. Modes are `fullscreen`, `borderless`, `windowed`. A single screen gets movable windows when both roles are active.

Check `echo "$XDG_SESSION_TYPE"` and `echo "$DISPLAY"` on the Pi. On Wayland with XWayland, the launcher prefers the X11 backend for this process only unless `GDK_BACKEND` is already set. If the compositor ignores placement, use `--windowed`, drag each role to its display, then F11. Validate display placement and touch mapping on the actual station.

Each recording gets a new UTC subdirectory under `output/`. Payload CSV uses the 35-column receiver layout with `PACKET_RECV` inserted after `CAM_STATUS`. Replies are saved in the command-echo column but are not counted as samples. The optional 13-column container input is stored in a separate CSV. Log downloads use `flight_logs.txt` with numbered repeats. Data reset starts a new session and **never truncates an older one**. A source change or backwards mission clock starts a separate recording.

| Flag | Purpose |
| --- | --- |
| `-g`, `-c` | Only graphs or only operator |
| `-psim`, `--demo` | Live built-in simulator, including recording |
| `-vis`, `--vis` | Extra standalone orientation window |
| `--replay [CSV]` | Native, read-only review; omit the file for the example |
| `--windowed`, `--omit-screen-resolution` | Movable windows |
| `--theme`, `--config`, `--tiles`, `--output`, `--profile` | Override appearance, configuration or data paths |
| `--no-joystick` | Skip controller detection |
| `--list-displays`, `--smoke` | Report bounds, or run a three-packet SIM deployment check and exit |
| `-debug`, `--debug` | Diagnostic logging |

### Offline maps

Use a separately supplied XYZ cache (`tiles/z/x/y.jpg`, JPEG/PNG/WebP) or pass a ZIP to `--tiles`. Optional `attribution.txt` at the cache root is shown on the map. Use imagery licensed for offline use. No map server runs in the app. To check coverage and pack an existing cache:

```sh
python tools/tiles.py tiles --zooms 14 16 --bounds 38.37 -79.62 38.39 -79.60 --zip site.zip
```

The bounds order is south, west, north, east. `--strict` fails on holes. The ZIP must be at most 128 MiB; individual tiles are limited to 4 MiB. The optional startup check uses exclusive upper X bounds in `map.tile_checker.ranges`; with no ranges it checks the starting tile.

## Browser replay

**Prebuilt ZIP**: extract it and run `python serve.py` in the extracted folder, then open `http://127.0.0.1:8080/`. Or serve the **contents of `site/`** from a static HTTP host. Do not double-click index.html: WebAssembly and module workers need HTTP. The local server only serves static files; it does not process a flight.

Choose **Open CSV**, play/pause, restart, skip, change rate (0.25×–8×), or drag the timeline. **Demo** restores the synthetic flight. **Tiles ZIP** reads local XYZ images. Files stay in browser memory. A bad file leaves the preceding flight available. Use one monotonic flight per CSV; split files at source changes or clock resets.

**Rebuild from source**, with the same Python environment active:

```sh
python -m pip install flet==1.1.4 flet-cli==1.1.4 flet-web==1.1.4
python tools/build_web.py
python tools/serve.py
```

The first build downloads Pyodide and CanvasKit. Deploy only `dist/web/`. The build explicitly stages `flight/`, `ui/` and `replay.py` as its entry point, not the desktop package, config, telemetry files or device libraries.

See [Engineering and verification](docs/ENGINEERING.md) for test commands, release builds and the protocol, and [Pi field checklist](docs/FIELD_CHECK.md) before replacing the existing station.
