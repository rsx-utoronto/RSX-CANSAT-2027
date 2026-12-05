"""Replay a simulated-pressure profile through the container's real flight code
on the PC (no board needed).

    python3 software/tests/replay_mission.py software/tests/profiles/nominal.txt
    python3 software/tests/replay_mission.py software/tests/profiles/*.txt
    python3 software/tests/replay_mission.py PROFILE --rows      # print every second
    python3 software/tests/replay_mission.py PROFILE --csv out.csv

How: compiles replay/mission_replay.cpp together with the real
container/src/sensor_manager.cpp and mission_manager.cpp, using the fakes in
software/tests/fakes for Arduino, flash and the sensor drivers. The profile's
pressures go in one per second, exactly like SIMP commands in simulation mode.

Hard checks (FAIL if broken):
  * states reached in order LAUNCH_PAD -> ASCENT -> APOGEE -> PQ_RELEASE
  * ASCENT not before the real launch; APOGEE not before the real apogee
  * at release, telemetry altitude <= 90 % of telemetry max altitude (C3)
  * landing detected before the profile ends

Reported (WARN, not FAIL): how late the release is compared with the real
90 % point of the flight. The moving average and the 3-sample debounce make
the release fire after the real 90 % crossing; how much is acceptable is a
team decision (--max-late-m sets the warning level, --strict makes it a FAIL).
"""

import argparse
import os
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
from pressure_profile import load_pressure_profile, pressure_to_altitude  # noqa: E402

ROOT = HERE.parents[1]
CONTAINER = ROOT / "software/firmware/container"
SOURCES = [CONTAINER / "src/sensor_manager.cpp", CONTAINER / "src/mission_manager.cpp",
           HERE / "replay/mission_replay.cpp"]
INCLUDES = [HERE / "fakes", CONTAINER / "include", ROOT / "software/firmware_lib/inc"]

STATE_ORDER = ["LAUNCH_PAD", "ASCENT", "APOGEE", "PQ_RELEASE"]
VALID_PA = (30000, 110000)  # same range SensorManager accepts
LAUNCH_ALT_M = 20.0         # only used to judge "launched too early"


def build(out_dir):
    """Compiles the replay program. Returns its path."""
    compiler = os.environ.get("CXX") or shutil.which("c++")
    if not compiler:
        raise RuntimeError("A C++17 compiler is required (set CXX or install c++).")
    exe = Path(out_dir) / "mission_replay"
    cmd = [compiler, "-std=c++17", "-Wall", "-Wextra", "-Werror",
           *[f"-I{p}" for p in INCLUDES], *map(str, SOURCES), "-o", str(exe)]
    result = subprocess.run(cmd, capture_output=True, text=True, timeout=120)
    if result.returncode:
        raise RuntimeError(f"replay compile failed:\n{result.stdout}{result.stderr}")
    return exe


def run(exe, pressures):
    """Runs the replay. Returns (events, rows, errors)."""
    result = subprocess.run([str(exe)], input="\n".join(map(str, pressures)) + "\n",
                            capture_output=True, text=True, timeout=60)
    events, rows, errors = [], [], []
    header = None
    for line in result.stdout.splitlines():
        if line.startswith("#"):
            (errors if "ERROR" in line else events).append(line[2:])
        elif header is None:
            header = line.split(",")
        else:
            rows.append(dict(zip(header, line.split(","))))
    if result.returncode:
        errors.append(f"replay exited with {result.returncode}")
    return events, rows, errors


def true_altitudes(pressures):
    """The flight as the profile describes it (ground = first sample), skipping
    invalid values like SensorManager does."""
    ground = pressures[0]
    alts, last = [], 0.0
    for p in pressures:
        if VALID_PA[0] <= p <= VALID_PA[1]:
            last = pressure_to_altitude(p, ground)
        alts.append(last)
    return alts


def parse_event(text):
    """'STATE A -> B t=1.0 alt=2 max=3' -> dict."""
    out = {}
    parts = text.split()
    if parts[0] == "STATE":
        out["from"], out["to"] = parts[1], parts[3]
    for p in parts:
        if "=" in p:
            k, v = p.split("=")
            out[k] = float(v)
    out["kind"] = parts[0]
    return out


def check(pressures, events, rows, errors, max_late_m, strict):
    """Returns (failures, warnings, summary lines)."""
    failures, warnings, summary = list(errors), [], []
    alts = true_altitudes(pressures)
    peak = max(alts)
    i_peak = alts.index(peak)
    i_launch = next((i for i, a in enumerate(alts) if a > LAUNCH_ALT_M), None)
    target = 0.9 * peak
    i_cross = next((i for i in range(i_peak, len(alts)) if alts[i] <= target), None)

    evs = [parse_event(e) for e in events]
    states = {e["to"]: e for e in evs if e["kind"] == "STATE"}
    order = [e["to"] for e in evs if e["kind"] == "STATE"]
    expected = STATE_ORDER[1:]
    if order != expected:
        failures.append(f"state sequence {order}, expected {expected}")

    if "ASCENT" in states and i_launch is not None and int(states["ASCENT"]["t"]) < i_launch:
        failures.append(f"ASCENT at t={states['ASCENT']['t']:.0f} s, before the real launch "
                        f"(t={i_launch} s)")
    if "APOGEE" in states and int(states["APOGEE"]["t"]) < i_peak:
        failures.append(f"APOGEE at t={states['APOGEE']['t']:.0f} s, before the real apogee "
                        f"(t={i_peak} s)")

    summary.append(f"true apogee {peak:.0f} m at t={i_peak} s; true 90 % point {target:.0f} m"
                   + (f" at t={i_cross} s" if i_cross is not None else ""))
    for name in expected:
        if name in states:
            e = states[name]
            i = min(int(e["t"]), len(alts) - 1)
            summary.append(f"  {name:<10} t={e['t']:6.1f} s   telemetry alt {e['alt']:6.1f} m"
                           f" (max {e['max']:.1f})   true alt {alts[i]:6.1f} m")

    if "PQ_RELEASE" in states:
        e = states["PQ_RELEASE"]
        i = min(int(e["t"]), len(alts) - 1)
        if e["alt"] > 0.9 * e["max"] + 0.05:
            failures.append(f"telemetry altitude at release {e['alt']:.1f} m is above 90 % of "
                            f"telemetry max ({0.9 * e['max']:.1f} m) (C3)")
        late_m = target - alts[i]
        late_s = (i - i_cross) if i_cross is not None else float("nan")
        summary.append(f"  release vs true 90 % point: {late_m:+.1f} m lower, {late_s} s later "
                       f"({100 * alts[i] / peak:.1f} % of true apogee)")
        if late_m > max_late_m:
            msg = (f"release {late_m:.0f} m below the true 90 % point "
                   f"(warning level {max_late_m:.0f} m)")
            (failures if strict else warnings).append(msg)

    landed = [e for e in evs if e["kind"] == "LANDED"]
    if not landed:
        failures.append("landing not detected before the profile ended")
    else:
        summary.append(f"  LANDED     t={landed[0]['t']:6.1f} s")
    return failures, warnings, summary


def replay_file(exe, path, max_late_m=10.0, strict=False, show_rows=False, csv_out=None):
    """Replays one profile and prints the result. Returns True on PASS."""
    pressures = load_pressure_profile(path)
    events, rows, errors = run(exe, pressures)
    failures, warnings, summary = check(pressures, events, rows, errors, max_late_m, strict)

    print(f"=== {Path(path).name}: {len(pressures)} samples")
    if show_rows:
        print("  t_s  pressure  altitude      max   v_mps  state")
        for r in rows:
            print(f"  {r['t_s']:>3}  {r['pressure_pa']:>8}  {float(r['altitude_m']):8.1f} "
                  f"{float(r['max_altitude_m']):8.1f} {float(r['vertical_speed_mps']):7.1f}  "
                  f"{r['state']}{' (landed)' if r['landed'] == '1' else ''}")
    for line in summary:
        print(line)
    for w in warnings:
        print(f"  WARN: {w}")
    for f in failures:
        print(f"  FAIL: {f}")
    print("  PASS" if not failures else "  FAILED")

    if csv_out:
        with open(csv_out, "w", encoding="ascii") as f:
            f.write(",".join(rows[0].keys()) + "\n" if rows else "")
            for r in rows:
                f.write(",".join(r.values()) + "\n")
        print(f"  rows saved to {csv_out}")
    return not failures


def main():
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("profiles", nargs="+", help="pressure profile file(s)")
    ap.add_argument("--rows", action="store_true", help="print every second")
    ap.add_argument("--csv", help="save the rows of a single profile to this CSV file")
    ap.add_argument("--max-late-m", type=float, default=10.0,
                    help="warn if the release is more than this far below the true 90 %% point")
    ap.add_argument("--strict", action="store_true", help="make the late-release warning a FAIL")
    args = ap.parse_args()
    if args.csv and len(args.profiles) != 1:
        ap.error("--csv needs exactly one profile")

    with tempfile.TemporaryDirectory(prefix="cansat-replay-") as tmp:
        exe = build(tmp)
        ok = all([replay_file(exe, p, args.max_late_m, args.strict, args.rows, args.csv)
                  for p in args.profiles])
    sys.exit(0 if ok else 1)


if __name__ == "__main__":
    main()
