# AGENTS.md

These instructions apply to the entire RSX-CANSAT-2027 repository.
Run commands from the directory containing `platformio.ini` unless otherwise specified.

Requirement IDs (C3, CTR16, F8, …) refer to the *CanSat Competition Guide 2027,
Rev 1.2e*.

## Mission in one paragraph

Two CanSats ride in one rocket (Aerotech J425, ~10 s delay to ejection). Each CanSat
is a **container** (Ø131 mm × 190 mm) holding a 2P **PocketQube (PQ)**. The judge
powers the container on; it transmits telemetry at **4 Hz**. At apogee the rocket
ejects both containers, which descend at **10 ± 3 m/s**. When the container descends
to **90 % of peak altitude** it releases the PQ (C3). **5 s after release** the
container drops to **1 Hz** telemetry and **stops transmitting when it lands**
(CTR16). The PQ is unpowered while stowed (limit switches), powers on at release,
transmits at 4 Hz, deploys two solar panels after 5 s, descends at 3–5 m/s, records
nadir video stabilised to ±10°, and on command deploys a 220 mm magnetometer boom and
rotates the camera view. Radio is **ESP-NOW** only (backup XBee optional).

## Repository layout

| Path | What it is |
|---|---|
| `platformio.ini` | **Single root PlatformIO project.** Envs: `ground_station` (default), `pq`, `container`. |
| `software/firmware/{container,PQ,ground}/` | Per-role `include/` + `src/`. Each env compiles only its own `src/`. |
| `software/firmware_lib/` | Shared library (symlinked into every env): `inc/` headers, `src/` sources, `library.json` deps. |
| `software/firmware_lib/inc/espnow_link.hpp` | ESP-NOW transport (implemented in `src/espnow_link.cpp`). |
| `software/firmware_lib/inc/drivers/` | Sensor drivers: `bmp581` (barometer), `ina236` (voltage/current). |
| `software/tests/` | Host tests, container logic harness, hardware simulation-flight script. See `software/tests/README.md`. |
| `software/Initial_testing/` | Old experiments. Not built. Leave alone. |
| `ground_station/gui-2026/` | **Preserved** last-year GUI. Do not modify. |
| `ground_station/gui-new/` | GUI under active development (Python 3.13, PyQt6 + pyqtgraph). |
| `ground_station/gs_radio_firmware/` | Old radio-bridge prototype. Not in any build. Reference only. |
| `electrical/` | KiCad 10 boards, blocks, `test/` bench sketches (BMP581, LSM6DSO, ADC, ESP-NOW range). |

## Build and test

Select the target explicitly with `-e`. A bare `pio run` builds `ground_station`.
If `pio` is missing from `PATH`, check `~/.platformio/penv/bin/pio` on macOS or
Linux and `~/.platformio/penv/Scripts/pio.exe` on Windows.

```sh
pio run -e container            # build one role
pio run -e ground_station -e pq -e container   # build all three
python -m unittest discover -s software/tests -p 'test_*.py' -v
```

- `firmware_lib` is shared: after changing it, build **all three** envs.
- **Never upload/flash** unless the user explicitly asks and names the port.
  Uploading replaces the board's firmware.
- The GUI has its own tests: `python -m unittest discover -s tests` from
  `ground_station/gui-new` (see `ground_station/README.md` for venv setup).

### Constraints from the host tests

- `test_boot_skeleton.py` asserts that the **PQ and ground-station** `main.cpp` files
  stay boot-only: no `Wire.`/`SPI.`/`WiFi.`/`EspNowLink::`, `pinMode`, `xTaskCreate`
  or `while (`. Each is compiled with only `firmware_boot.cpp`. Wiring real logic into
  either one **requires moving that role out of `BOOT_ONLY_ROLES` in the same change**,
  as was done for the container.
- `test_container_logic.py` compiles `mission_manager.cpp` and `telemetry.cpp`
  on the host with `-std=c++17 -Wall -Wextra -Werror`. Keep those files
  (and the headers they include, including `config.hpp`) free of Arduino headers.
  Hardware code goes in other modules.

## Architecture

- **Topology (X3–X6):** container ⇄ ground station, PQ ⇄ ground station. Flight nodes
  never talk to each other. Peer with the GS MAC explicitly, filter received packets by
  MAC, **never use the broadcast address**. ESP-NOW payload max is 250 bytes. Team
  channel is assigned by the competition (X2).
- **Wire format: ASCII CSV (team decision 2026-11-21).** Rules are at the top of
  `software/firmware/container/include/telemetry.hpp`. The container sends one judges'-format CSV line per
  ESP-NOW packet, with no terminator. The ground radio bridge forwards each payload
  unchanged plus `\r\n`. The GUI splits on `\r`/`\n`, so **never send binary structs
  over the air**: they can contain those bytes. The old binary `ContainerPacket`,
  `PQPacket` and serializers (`firmware_lib` `protocol.hpp`, `telemetry.*`) were
  removed; they are in git history.
  The PQ format is still open (`**CHECK:**` in `PQ/include/pq_telemetry.hpp`, which
  holds the PQ field list). Under this decision it should become CSV too.
- **GUI side** (`gui-new/code/data/process.py`): lines matching `^\d+C,` are container
  telemetry. They are parsed into `ContainerTelemetry`, plotted (Pa shown as kPa), and
  saved verbatim to `code/output/container_telemetry.csv`. Lines starting with `#` are
  container debug output and are ignored. Everything else still goes to last year's
  34-column payload parser.
- **Commands** use the existing GUI format `CMD,<team>,<OP>[,<value>]`, as ASCII over
  ESP-NOW. The container also accepts them on USB serial, for bench testing.
- **ESP-NOW receive callbacks run in the Wi-Fi task**: copy bytes, set a flag, return.
  Never block or do I2C inside them.

### Container firmware (most developed role)

Under `software/firmware/container/`, `src/main.cpp` runs the non-blocking loop
in this order — commands → sensors → state → release hardware → persistence →
telemetry. Module headers live in `include/` and implementations in `src/`.

| Module | Role | Host-testable |
|---|---|---|
| `sensor_manager` | BMP581, INA236, release hardware, SIMP substitution, mission time, UTC and NVS recovery. `RST` clears the flight record and retains the CAL reference. | with fakes |
| `mission_manager` | `IDLE →(ARM) LAUNCH_PAD → ASCENT → APOGEE → PQ_RELEASE`, release requests, MECH_STATE, clearance timing, landing and SIM mode. | yes |
| `telemetry` | Parses commands, builds CMD_ECHO, formats CSV and selects the 4 Hz / 1 Hz / off schedule. | yes |

`IDLE` is internal ("not armed") and is reported as `LAUNCH_PAD` in telemetry. Safety
rules in `main.cpp`: `CAL` only on the pad; `SIM` can't be turned on after launch;
`RST` only on the pad, after landing, or during simulation.

### PocketQube body yaw and camera stabilisation

**Capture two references once, then correct both continuously.** The solar
panels return the PQ to its original body heading. The camera keeps the nadir
image within ±10° of its original combined heading (C8, PQ15), shifted only by
explicit view commands (C11, PQ17–18). Positive yaw is clockwise from above.

In `software/tools/spin_sim/spin_sim.cpp`, “initial” means the instant of
lock after spin damping. Before lock, the camera is parked. Once the panels
deploy and the absolute yaw rate stays below 20°/s for 1 s, capture both values
from the same control cycle. Confirm this timing before flight integration.

- `ψ₀` is the PQ body heading at lock. It stays the panel loop's target.
- `θ₀` is the AS5600 camera angle relative to the body at lock. The initial
  picture heading is `P₀ = wrap360(ψ₀ + θ₀)`. A centred camera gives `θ₀ = 0°`,
  but the calculation must also work with a nonzero encoder reading.

Run both corrections in parallel at 100 Hz using current body heading `ψ` and
bias-corrected body yaw rate `ω` in degrees per second.

1. **Panels.** In Hold, `SpinController` converts `wrap180(ψ₀ − ψ)` to a target
   yaw rate, then uses rate error to command panel twist. One servo twists
   both panels through a reversing linkage. Camera commands and camera travel
   limits must never change the body target.
2. **Camera.** `MissionManager` accumulates requested turns into `Δ` modulo
   360°, including turns received before lock. `CameraPointing` recomputes
   the absolute camera position relative to the body each cycle.

   ```text
   picture target      = wrap360(P₀ + Δ)
   predicted body yaw  = ψ + ω × kCamLeadS
   camera target       = wrap180(picture target − predicted body yaw)
   ```

   The rate term predicts motion over the drive delay (currently 35 ms of
   total lead). Even at zero rate, a displaced body still needs compensation.
   As the panels return the body to `ψ₀`, the camera returns to `θ₀ + Δ`
   modulo 360° when reachable. Never accumulate successive camera targets.
3. **Drive.** Choose the nearest equivalent position within ±135°. Clamp and
   flag `saturated()` if unreachable. The body recentring proposal in
   `camera_pointing.hpp` and `config.hpp` conflicts with the fixed body target.
   At 200 Hz, `CameraDrive` runs the DC gearmotor and H-bridge position PID
   using `target − measured` directly. Wrapping this motor error could route
   the stage through the forbidden region and damage the wiring.

**Integration and checks.** `software/firmware/PQ/src/main.cpp` still only boots.
The simulator models camera delay and slew. Bench-check the motor PID, encoder
zero and sign, travel and lag. At lock, `CameraPointing` falls back to the last
command if the encoder reading is invalid. Verify the measured angle before
relying on the combined reference.

When the boom magnetometer becomes valid, keep the heading estimate and both
references in one coordinate frame. An initial difference between gyro zero
and magnetic north can otherwise move both physical headings. Test with a
nonzero initial yaw and a nonzero camera angle. Check body and picture errors
separately and verify a camera turn leaves the panel target unchanged.

## Requirements that drive software (keep these in mind)

**Container telemetry (CTR14/15/16, CSV order on the ground):**
`ID(team#+C), MISSION_TIME (s, 1 ms res), PACKET_COUNT, COMMAND_COUNT, MODE (F/S),
ALTITUDE (0.1 m), PRESSURE (1 Pa), TEMPERATURE (0.1 C), BATT_V, BATT_I (1 mA),
MECH_STATE (hex: bit0 mechanism activated, bit1 PQ released), STATE, CMD_ECHO`
(no commas in any field). CTR21 asks for battery voltage to 0.01 V.

**STATE values the judges expect:** `LAUNCH_PAD`, `ASCENT`, `APOGEE`, `PQ_RELEASE`.
Our internal `IDLE` (not armed) is reported as `LAUNCH_PAD`.

**Minimum commands (CTR28):** `SIM` (ENABLE then ACTIVATE, both required before
simulation mode, F6), `SIMP` (pressure value, sent at 1 Hz), `CAL` (zero altitude),
`ARM` (enable launch detection, so this is what moves `IDLE → LAUNCH_PAD`), `MEC`
(manual mechanism control). Plus setting the time to UTC within 1 s (F3).
The container currently echoes `CX,ON` as `CXON` and `SIMP,101325` as `SIMP101325`.

**Flight software (F1–F8):** packet count and mission time must **survive processor
resets** (F1, F2). Zero-altitude calibration and other configuration state must
survive resets (F8). In simulation mode only pressure/altitude are replaced; every
other field stays a real reading.

**Hardware facts with software impact:** the container audio beacon and the PQ beacon
must **not** be software controlled (CTR26, PQ36). The container needs sensors for
"release mechanism fully deployed" (CTR11) and "PQ cleared the rail" (CTR12). The
container records video of the release (CTR13). Batteries: no LiPo (E1).

**PQ telemetry/sensors** are in guide pages 25–26 (IMU, mag in mGauss, GNSS, solar
voltages to 0.01 V, MECH_STATE bits 0–3, IMAGE_STABILIZATION, SCIENCE_EXP).
`PqTelemetryFrame` in `PQ/include/pq_telemetry.hpp` mirrors it.

## Known gaps / decisions pending

Search the code for `**CHECK:**`. Each one marks something that must be verified
before flight. The most important ones:

1. **Release hardware** awaits actuator design in `SensorManager::activateRelease()`.
   Bench builds assume clearance on activation until the CTR12 switch is fitted.
2. **Placeholders in `config.hpp`:** team ID, ESP-NOW channel and ground-station MAC
   (until the MAC is set, telemetry goes to USB serial only), I2C pins, INA236 address.
   The container board isn't drawn yet. The INA236 driver is untested on hardware.
3. **Mission time across resets** loses up to ~1 s until the RTC is added (planned).
   Mission time counts from the last `RST`, so `RST` belongs in the launch checklist.
4. **Thresholds** (launch, apogee, landing) are first guesses. Tune them with the
   judges' simulation profile (`software/tests/container_sim_flight.py`).
5. **MEC** only implements `REL…`. Agree the full format with the GUI.
   **GUI mismatches:** the GUI sends commands as team `1011` (`commands.py`), while the
   firmware's `kTeamId` is `1000`. The container drops commands for other teams, so
   these must match. The GUI's state list has no `PQ_RELEASE`, so that state isn't
   highlighted yet.
6. The PQ and ground entry points still run only the boot code. The PQ camera
   and spin controllers await integration as described above.

## Working conventions

- **Plan first.** For non-trivial changes, explain the plan and list the files you will
  touch, then wait for approval. Don't commit, push or stage unless asked.
- **Comment the why**, and use units in names (`altitude_m`, `pressure_pa`,
  `battery_ma`). Internally use **Pa**, not hPa (the Adafruit BMP5xx library reports
  hPa; `Bmp581` converts it).
- Mark anything that needs hardware or mission confirmation with a `**CHECK:**`
  comment, so the team can find it with one search.
- **Never block in flight code.** No `while` waits for sensors or serial. A missing
  sensor reports through health flags and the code keeps running. Rate-limit
  with `millis()` deltas (unsigned subtraction handles wraparound).
- Put tunables and hardware assignments in the role's `config.hpp`
  (`FirmwareConfig::k…`), not as magic numbers.
- Save the flight record on commands, state changes and once per second otherwise.
  CAL also saves the ground pressure in the sensors namespace.
- Keep `gui-2026/`, `gs_radio_firmware/` and `Initial_testing/` unchanged. Electrical:
  KiCad 10 only; never modify existing parts in `electrical/lib/`.

## Key dates (Appendix H)

PDR due **2027-01-28**, CDR due **2027-04-01**, environmental test doc due
**2027-05-21**, FRR **2027-06-11**, launch **2027-06-12**, PFR **2027-06-13**.
