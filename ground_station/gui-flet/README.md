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

**Windows x64.** Either use the per-user MSI (Start menu → RSX Flightdesk) or extract the portable ZIP to a writable location. Start `Demo.cmd` to rehearse, `Replay.cmd` to review a file, `Maps.cmd` to prepare an offline cache, or `Flightdesk.exe` for the two disconnected station windows. Keep `config.toml`, `client` and `_internal` together. From a terminal, the executable accepts the same flags as the Python launcher.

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
5. **Setup**: choose computer UTC or GPS time, set a GPS centre and radius in metres, select flight control or run a pressure profile. ENABLE, then ACTIVATE. The pressure stream starts on the receiver's `SIM_START` reply at 1 Hz, repeats its last sample, and ends on DISABLE, stop, reset or disconnect. **Setup → Profile** selects the 56-s demo, a new 156-s rehearsal or your own SIMP file. Disable pressure streaming before changing the profile. On the built-in SIM choose **First pressure** for height relative to launch, or **Sea level** for standard pressure altitude. This changes the local simulator, not the readings sent to a receiver. The exact 2026 data remains external; use `--profile ../gui-2026/code/media/team1011_sim_data.txt` from this source folder, or select the file in Setup.
6. **Devices**: select the servo and angle, DC input, camera or mechanism. Review the destination and exact message before confirming a movement. **Advanced** holds controller settings, forwarding, custom ASCII, CPU restart and a local data reset. Numeric fields open a keypad. The keyboard icon opens a touch keyboard for custom messages. Editing does not transmit.
7. The two logs have independent **Hold** and **Latest** controls, UTC stamps, repeat counts and error styling. Page arrows appear after 120 entries. Earlier pages remain available until data reset; page back to pause that pane without stopping acquisition. TX describes a local write, not an acknowledgement. **Restart live view** in Connection replaces just the viewer; acquisition and history stay in the operator session. Closing either primary window ends the station. The optional orientation window can close independently.

### Inspect without pausing

- Tap a plot or its header to expand. Drag across a chart to snap to a packet; the cursor links all charts and the GPS marker. The header still reports the newest packet. Use the arrows to pan, +/− or a wheel to change the time span, and **Follow** to return to the latest readings. The default is 50 seconds of a 500-sample history.
- In an expanded chart, tap **Inspect** to cycle through **Pan** and **Box zoom**. **Axes** lets you type or tap minimum and maximum values, shift or zoom each axis, choose **Auto** or **Fixed**, or **View all** retained points. A fixed time range is local to that plot. **Follow** resets chart settings. Stepping through a replay preserves fixed scales.
- **Export** saves visible or buffered chart CSV, a PNG, SVG or a standalone Matplotlib script. Native Python installs with Matplotlib also offer **Open plot**. These exports are separate from the complete station recording.
- Battery uses independent volts (left) and milliamps (right), with one shared time axis. Missing values and skipped packet numbers break lines. Altitude includes phase markers. The three-axis plots distinguish linear acceleration, angular rate and angular acceleration.
- Drag or pinch the map. Use the crosshair or double tap to follow GPS; the target icon fits a requested radius. Tap the first fix or target to see its coordinates and the requested radius. The next valid fix resumes following after a target preview, unless you pan. The trail and altitude view hold the first landing; use the play/pause icon on expanded altitude to inspect post-landing samples. Recording and the other plots keep advancing. Without tiles, the coordinate grid, scale, trail, target and coordinates remain available.
- Tap the horizon for the orientation model. Drag to orbit, double tap to reset. Auto uses the quaternion when available; the gyro estimate is an alternative, not an absolute heading. The speed vector uses GPS differences with transmitted velocity as fallback. The pitch ladder uses 5° steps with numbered 10° marks. Motion arrows are smoothed for display, fade after two seconds and disappear after five; paused replay uses the sample clock.
- **More telemetry** includes phase history, skipped steps, both cameras, controller, GPS, command echo, calibration and numeric channels. Narrow windows switch to a horizontally scrollable instrument strip. **Display** selects day, night or either high-contrast scheme. It can toggle the phase pulse and the strip with GPS height/time, command echo, calibration, joystick values and input quality. F11 toggles fullscreen; Escape leaves it.

### Configuration and recordings

`config.toml` paths are relative to that file. CLI paths are relative to the current shell directory. The two role defaults are 1600 × 900 (live) and 1920 × 540 (operator). The best resolution match wins among unused monitors. Set zero-based `monitor` indices under each window section to override. Modes are `fullscreen`, `borderless`, `windowed`. A single screen gets movable windows when both roles are active.

Check `echo "$XDG_SESSION_TYPE $DISPLAY $WAYLAND_DISPLAY"` on the Pi. A Wayland-only session can start the native client without X11; the compositor controls final window placement. On Wayland with XWayland, the launcher prefers the X11 backend for this process only unless `GDK_BACKEND` is already set. If the compositor ignores placement, use `--windowed`, drag each role to its display, then F11. Validate display placement and touch mapping on the actual station.

Each recording gets a new UTC subdirectory under `output/`. Payload CSV uses the 35-column receiver layout with `PACKET_RECV` inserted after `CAM_STATUS`. Replies are saved in the command-echo column but are not counted as samples. The optional 13-column container input is stored in a separate CSV. Log downloads use `flight_logs.txt` with numbered repeats. Data reset starts a new session and **never truncates an older one**. A source change, a backwards jump greater than one second, or a return to zero with a restarted packet counter starts a separate recording. A short late arrival is recorded in order, not used to rewind the indicators.

- **station.csv** records connection activity and all TX/RX log events without collapsing repeats. **rejected_input.csv** retains UTC, reason and original input for rejected and partially repaired samples. Overlong lines keep a bounded prefix. A failed sensor becomes blank, not zero.
- The sample counter and mission timestamp stay as received. For colliding timestamps, chart and replay time use separate nominal 4 Hz positions, not measured sub-second timing. **Previous packet / Next packet** inspect each arrival. Chart CSV includes both original time and the derived `PLOT_SECONDS`.
- **CHECK:** the camera, mechanism and controller dialects depend on the receiver. Numeric values remain the default. Set `mechanism_ids`, `camera_ids` and `joystick_ids` separately; `"labels"` uses literal names. Dropdowns also accept `"legacy"` (numeric initially, then text after a selection). Controller forwarding still needs explicit approval and manual feedback.

| Flag | Purpose |
| --- | --- |
| `-g`, `-c` | Only graphs or only operator |
| `-psim`, `--demo` | Live built-in simulator, including recording |
| `-vis`, `--vis` | Extra standalone orientation window |
| `--replay [CSV]` | Native, read-only review; omit the file for the example |
| `--windowed`, `--omit-screen-resolution` | Movable windows |
| `--theme`, `--config`, `--tiles`, `--output`, `--profile` | Override appearance, configuration or data paths |
| `--prepare-maps` | Open just the standalone native map selector; `--tiles` chooses a directory |
| `--no-joystick` | Skip controller detection |
| `--list-displays`, `--smoke` | Report bounds, or run a three-packet SIM deployment check and exit |
| `-debug`, `--debug` | Diagnostic logging |

### Offline maps

Open **Maps** or run `python src/main.py --prepare-maps`. Drag a rectangle over the cached map or coordinate grid, or type bounds. Set the zoom levels and check the tile count. Save a URL list or supply your own authorized XYZ template and attribution to download missing images. No download runs automatically. **Cancel** keeps completed tiles. Only this standalone preparation tool contacts the supplied provider; the station and replay read local files.

Use a separately supplied XYZ cache (`tiles/z/x/y.jpg`, JPEG/PNG/WebP) or pass a ZIP to `--tiles`. Optional `attribution.txt` at the cache root is shown on the map. Use imagery licensed for offline use. No map server runs in the app. To check coverage and pack an existing cache:

```sh
python tools/tiles.py tiles --zooms 14 16 --bounds 38.37 -79.62 38.39 -79.60 --zip site.zip
```

For command-line preparation, add `--template "$XYZ_TEMPLATE"` and either `--urls site.txt` or `--download --credit "Provider credit"` to the bounds and zooms. The template must contain `{z}`, `{x}`, `{y}`. URL-list formats (`--format`): `simple`, `with_paths`, `fdm_list`, `idm_batch`, `idm_cmd`. Command lists are for inspection and are never executed by the planner. Exports contain the provider URL, including any access parameters; keep them private. Use a fresh cache when changing providers.

The bounds order is south, west, north, east. `--strict` fails on holes. The ZIP must be at most 128 MiB; individual tiles are limited to 4 MiB. The startup check covers zooms 12–19 at the 2026 site and uses exclusive upper X bounds in `map.tile_checker.ranges`; with no ranges it checks the starting tile.

## Browser replay

**Prebuilt ZIP**: extract it and run `python serve.py` in the extracted folder, then open `http://127.0.0.1:8080/`. Or serve the **contents of `site/`** from a static HTTP host. Do not double-click index.html: WebAssembly and module workers need HTTP. The local server only serves static files; it does not process a flight.

Choose **Open CSV**, play/pause, restart, skip, change rate (0.25×–8×), or drag the timeline. **Demo** restores the synthetic flight. **Tiles ZIP** reads local XYZ images. Files stay in browser memory. A bad file leaves the preceding flight available. Isolated bad lines and missing readings are called out on import. Use one flight per CSV; split files at source changes or clock resets. Desktop-only actions, hardware libraries and the map downloader are excluded from the web build.

**Rebuild from source**, with the same Python environment active:

```sh
python -m pip install flet==1.1.4 flet-cli==1.1.4 flet-web==1.1.4
python tools/build_web.py
python tools/serve.py
```

The first build downloads Pyodide and CanvasKit. Deploy only `dist/web/`. The build explicitly stages `flight/`, `ui/` and `replay.py` as its entry point, not the desktop package, config, telemetry files or device libraries.

See [Engineering and verification](docs/ENGINEERING.md) for test commands, release builds and the protocol, and [Pi field checklist](docs/FIELD_CHECK.md) before replacing the existing station.
