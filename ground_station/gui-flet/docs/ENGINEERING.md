# Engineering and verification

## Ownership and boundaries

This is an independent implementation of the 2026 user workflows and external file/wire contracts. The original was used as a behavioral reference. The new application needs no files, widgets, code, graphics or running processes from earlier stations.

- **`src/flight/`**: standard-library-only telemetry, deterministic examples, mission history, attitude, playback and map geometry. A single immutable snapshot contains a coherent cut of each flight, including phase changes and the path.
- **`src/desktop/`**: a worker owns the serial handle, simulator, pygame input, pressure clock and file handles. The operator queues typed intents with a session generation. Disconnect, reconnect, restart or reset invalidates outdated submissions. A send error does not pretend the command was received.
- **`src/ui/`**: shared presentation. Two independent native Flet clients use separate local transports and one Python process, so no second serial reader or network API is needed. The read-only client can be restarted from the operator's Connection section. The orientation client is optional. Refreshing an instrument is independent of logging.
- **`src/replay.py`**: only a Player and a Dashboard. The static build uses Flet publish with locally supplied Pyodide, pure Python dependencies and a relative module URL. The app tar is built from an allowlist rather than the repository root. The replay has no command controls, station worker, local recording or serial access.
- The scientific panels use Flet Canvas rather than scaling mA into volts. Each visible axis has its own bounds and inverse unit labels. The display time axis follows mission time where possible and resolves collisions in receive order. Canvas, exported SVG and both native and browser replay use the same geometry. Live dashboards never fetch tiles.

## 2026 workflow map

Use this as an acceptance index. The checks below run against synthetic inputs; on-device acceptance is separate in [FIELD_CHECK.md](FIELD_CHECK.md).

| Operator task | New location | Repeatable checks |
| --- | --- | --- |
| Launch one or both displays, move between displays, open the optional model | `src/main.py`, `desktop/settings.py`, `desktop/launch.py` | `tests/test_views.py`, `tools/smoke_desktop.py` |
| Watch altitude and state changes, power on two scales, XYZ acceleration, angular rate and angular acceleration | Live data → five plots, shared cursor and Follow | `tests/test_data.py`, `tests/test_views.py`, `tools/rehearse.py` |
| Track first fix, path, final point, GPS centre and radius, offline map coverage | GPS track → zoom, follow or fit target | `tests/test_distribution.py`, `tools/tiles.py`, `tools/smoke_web.py` |
| Read attitude, joystick position, command echo, camera bits, link health, GPS, calibration, skipped phases | Live data → Attitude and More telemetry | `tests/test_data.py`, `tests/test_views.py` |
| Inspect the rotating payload, gyro estimate, acceleration and motion vectors | Tap the horizon, or launch with `-vis` | `tests/test_views.py`, both smoke tools |
| Connect, use the simulator, review commands, calibrate and operate devices | Operator → six sections listed below | `tests/test_commands.py`, `tests/test_station.py`, `tools/smoke_desktop.py` |
| Hold either log, review errors, retrieve a log, end telemetry, start a new recording | Operator → logs, Mission and Advanced | `tests/test_station.py`, `tests/test_views.py`, `tools/smoke_desktop.py --full-flight` |
| Switch day, night or contrast themes and use touch-only entry | Display menu; Operator → numeric or text keyboard | `tests/test_views.py`, both smoke tools |
| Review a saved receiver CSV, including one from the old station | Native `--replay` or browser → Open CSV | `tests/test_data.py`, `tools/rehearse.py`, `tools/smoke_web.py` |

The native session is the only owner of writable files and devices. The browser deliberately exposes inspection and playback only. Recordings, pressure data and licensed map caches are inputs, not bundled legacy assets. The separate native map planner selects an area, estimates coverage, exports URL lists and can download imagery only from an explicitly supplied source. The CLI still audits and packages local XYZ files. No preflight or desktop module is imported by replay.

## Contract notes

Payload: 23 base fields followed by optional flight control, scalar-first quaternion W/X/Y/Z, velocity X/Y/Z, and acceleration X/Y/Z. A complete wire packet has 34 fields. The receiver adds the local count at zero-based index 23 to form 35 columns. Missing channels are not substituted with zero. Payload pressure is transmitted in kPa, normalized to Pa internally and retained as received in CSV. The additional 13-column container format uses a numeric ID followed by C and pressure in Pa. This is input compatibility, not a change to the 2026 command set.

The receiver accepts CR, LF and CRLF, including split frames. Live decoding never interprets a 35th column as evidence of a local counter. A single trailing delimiter on a full radio line is accepted. File headers bind channels by name; a headerless full receiver row needs an integral receive count. A shortened radio record may end after altitude if the identity, clock, counter, mode and state survive. A numeric control label is ambiguous and fails closed.

An unreadable frame or malformed structure is rejected, but an isolated bad measurement is blanked. Integer-valued decimal flags such as `1.0` are normalized. Recovered rows remain in the main CSV. Both kinds of incident go to `rejected_input.csv`, preserving the original line (escaped bytes for invalid UTF-8; at most the first 16 KiB for oversize input). `station.csv` keeps individual TX, RX and local log entries while connected; the two held views page through the entire session independently. Only telemetry files count toward the recording indicator.

**Time and phase:** the header uses the original mission clock and a monotonic receive-age clock. The plotted/replayed coordinate advances to the next strictly later mission stamp, or uses a nominal 0.25 s slot for collisions, subdividing any remainder near a second boundary. This is not a measured arrival timestamp. A backwards jump of up to one second is treated as reordering unless the clock returns to zero with a restarted counter. Source changes and larger regressions split live files and are rejected on single-flight import. Delayed samples remain accessible in the timeline but do not regress status, pose or GPS. Phase markers use the derived time; the strip uses the most recent prior phase and excludes already reached phases from upcoming steps. On LANDED the first approach buffer and GPS trail are retained while acquisition continues.

**Chart controls:** the time axis is linked by default. Explicit per-plot windows, manual Y bounds, pan and box zoom are clipped to the chart. Battery has independent left and right scales. The export panel offers a visible/buffer CSV, actual plot PNG, vector SVG and runnable Matplotlib script. The optional native Matplotlib window uses a separate interpreter with no serial access; install with `python -m pip install matplotlib` for that feature. The portable builds offer the script without adding Matplotlib to the runtime. Raw sensor values are never filtered for export; only the model's arrows use smoothing and individual expiry times.

Outgoing messages are one ASCII line terminated with CR. The default team is 1011, configurable in TOML. Standard commands are prefixed with `CMD,<team>,`; custom messages are sent as entered, without adding a team prefix. The command encoder is independent of the GUI. A confirmation shows the actual destination and encoded body for disruptive actions.

| Group | Behaviors |
| --- | --- |
| Connection | Refresh, open SIM or serial, disconnect, TEST, restart viewer |
| Mission | CX ON/OFF, LOG; payload log lines are isolated from normal packet parsing until the end delimiter |
| Setup | ST with UTC clock or GPS, GPS latitude/longitude/radius, SIM ENABLE/ACTIVATE/DISABLE, SIMP stream, FLIGHT_CTRL |
| Calibration | CAL, CAL2 for ACCE, TOF, MAG, GYRO or NEXT |
| Devices | Servo indices 0–4, DC, two camera switches and status, four mechanism selections |
| Advanced | Joystick sensitivity and poll interval, explicit forwarding, custom text, RST, non-destructive local data reset |

The old camera and mechanism selectors could mix numeric IDs and dropdown text. This implementation defaults to numeric camera IDs 1–2 and mechanism indices 0–3. Choose `numeric` or `labels` for each of `mechanism_ids`, `camera_ids`, `joystick_ids`. If not overridden, camera and joystick inherit the mechanism style. The optional `legacy` dropdown setting begins numeric and switches to literal text on selection; a joystick inheriting this setting stays numeric. The review and worker both use the selection state captured in the request. Verify the intended receiver dialect with a bench emulator before live operation. Servo input is checked before transmission: ±90° normally, ±60° for the aileron and −55° to +90° for the egg channel.

A joystick is detected without forwarding input. Manual selection requires a connected controller; forwarding additionally needs a manual response/telemetry state and explicit operator confirmation. Roll/pitch/yaw use axes 0/1/2, with a 0.05 dead zone. Buttons 0–5 retain the 2026 index map 3, 2, 0, 1, 0, 1. Forwarding turns off on controller loss, a change away from manual mode, log transfer, disconnect, stop or session reset. Re-enable explicitly after recovery.

Pressure profiles accept one positive integer in Pa per line or team-matched `CMD,<team>,SIMP,<Pa>` records. Blank lines and # comments are ignored. A malformed or mismatched profile is reported, never replaced silently with a different file. The built-in example is new synthetic data, not a competition profile. In the simulator, enabling pressure mode lets the operator start without a separate altitude calibration. Select first-pressure height or pressure altitude relative to 101325 Pa. Vertical speed is the one-second difference of the selected altitude; vertical accelerometer data includes gravity and the change in velocity. The horizontal track follows actual airborne duration. Landing is evaluated relative to launch, not sea level: after takeoff, below 0.5 m, or following descent with three stable intervals near the site (within 5 m and at most 0.25 m/s). These rules apply only to synthetic telemetry. Neither measured altitude nor an incoming real phase is rewritten.

An old 2026 TOML file can be supplied explicitly via `--config`. The legacy display-role settings, day/night and high-contrast flags, tile-column checks and palette, status, logs, inputs, graph and visualization roles are understood. RGB(A) tuples and the legacy color names work alongside hex colors. Override graph `pen_colors` and `pen_width` per mode. The Flet `[themes.<name>]` tokens take priority over imported palette colors. Older widget styles are not required. When a legacy configuration lacks an output location, recordings default to this application's `output` directory, not the previous station. For an explicitly selected legacy config, a matching sibling `media/team<team>_sim_data.txt` is used when present, with sea-level reference by default. `--profile` always overrides it.

## Validation

Run from this folder using the activated environment. The test suite uses generated inputs and fake devices. It does not need Qt, the other GUIs, a map provider or a radio.

```sh
python -m pip install -r requirements.txt
python -m pip install pytest ruff
python -m pytest -q
ruff check src tests tools
python tools/rehearse.py
python tools/smoke_desktop.py --screenshots build/checks
```

- The fast suite covers wire bytes, optional channels, quaternion and GPS calculations, independent plot scales, capture/reset and failed storage, sim pressure timing, controller removal, stale submissions, log transfer, map geometry and archives, multiple monitor geometries, themes and touch controls. A pySerial loopback test checks actual framing. The 7,200-row check simulates 30 minutes at 4 Hz using **whole-second radio timestamps** on a virtual clock, not a Pi benchmark. `test_recovery.py`, `test_touch.py` and `test_preflight.py` cover the migration regressions; network downloads are faked in tests.
- The desktop exercise opens three local SIM windows, tests the two keypads, GPS, camera, confirmation/cancellation, held logs, viewer restart and closure. It is designed for a large desktop with the full two-log layout. For a full one-minute flight use the following, then replay the resulting CSV in a browser:

```sh
python tools/smoke_desktop.py --full-flight --screenshots build/checks
python -m pip install flet-cli==1.1.4 flet-web==1.1.4 playwright
python tools/build_web.py
python -m playwright install chromium
python tools/smoke_web.py --csv build/checks/simulated-flight.csv --screenshots build/checks
```

Use `--channel msedge` or `--channel chrome` with an installed browser instead of downloading Chromium. The browser test blocks non-local requests and WebSockets, checks a cold start and exercises imports, invalid-file recovery, seek in both directions, plots, map gestures, orientation, themes and narrow layouts. Omit `--csv` to use generated example data. A provided test CSV should span 0–60 s.

## Release packaging

- **Pi:** install `packaging` in the build environment. `python tools/build_pi.py --fetch` downloads the official [1.1.4 release](https://github.com/flet-dev/flet/releases/tag/v1.1.4) Debian ARM64 light client and platform wheels. It verifies the release SHA-256, ELF machine, dependency metadata for each supported Python version, and ZIP integrity. Omit `--fetch` to build again using the cache. Only source files and the designated ARM64 dependencies are bundled. These checks do not execute the ARM binaries.
- **Windows x64:** use a fresh Windows venv with `requirements.txt` plus `pyinstaller==6.22.3`. Run `python tools/build_windows.py` and distribute the whole `dist/win64/Flightdesk` folder. For another build choose a new `--output` directory to avoid touching a prior distribution. Verify `Flightdesk.exe --smoke --windowed --vis`.
- **Windows Installer:** optionally run `py -3.11 tools/build_msi.py dist/win64/Flightdesk` on the untouched portable directory. Only MSI authoring uses the Windows `msilib` component in CPython 3.11/3.12 x64. The result installs per user under LocalAppData, with its own product identity and four Start menu shortcuts. Use a fresh build as input, never a folder containing recordings. Verify by administrative extraction to a temporary directory and compare file hashes; separately test install/uninstall on a disposable Windows user before rollout.
- **Desktop sessions:** use the native launcher. On pure Wayland the pinned Flet runtime's X11-only headless check is overridden only for the lifetime of the native window group and then restored. Headless startup and web-server overrides still fail. Final window placement belongs to the compositor.
- **Replay:** `python tools/build_web.py` produces `dist/web/`. Serve WASM as `application/wasm` and MJS as JavaScript. No service worker cache or package downloads are required at run time. Keep app recordings and native binaries out of the web root.

If deploying a new revision, use a fresh directory and a separate recording root. The former 2026 application is unchanged and remains a separate launch option.
