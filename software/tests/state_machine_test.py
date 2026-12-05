"""Feed altitude data to the container's REAL state machine and see the states.

Compiles state_machine_driver.cpp together with the real
software/firmware/container/src/mission_manager.cpp, then drives it.
Only the state machine is tested: no pressure, no sensor filter (for the whole
chain use replay_mission.py).

Command line, with an altitude file:
    python3 software/tests/state_machine_test.py software/tests/altitude_profiles/example_flight.txt
    python3 software/tests/state_machine_test.py FILE --rows          # every sample
    python3 software/tests/state_machine_test.py FILE --dt 1.0        # file has no times: 1 s apart

Altitude file: one sample per line, "altitude_m" or "time_s,altitude_m".
'#' starts a comment; blank lines are ignored. Without times, samples are
--dt seconds apart (default 0.1 s, the real barometer rate).

From Python (how the unit tests use it):
    import state_machine_test as smt
    exe = smt.build(tmp_dir)
    result = smt.run_flight(exe, [0, 0, 30, 60, ...], dt_s=0.1)
    result.state_sequence()   # ['LAUNCH_PAD', 'ASCENT', 'APOGEE', 'PQ_RELEASE']
    result.transition("PQ_RELEASE")["alt"]
    result.landed
"""

import argparse
import os
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
CONTAINER = ROOT / "software/firmware/container"
SOURCES = [CONTAINER / "src/mission_manager.cpp", HERE / "state_machine_driver.cpp"]
INCLUDES = [CONTAINER / "include", ROOT / "software/firmware_lib/inc"]

FLIGHT_ORDER = ["LAUNCH_PAD", "ASCENT", "APOGEE", "PQ_RELEASE"]


# --------------------------------------------------------------------------
# Building and running the driver
# --------------------------------------------------------------------------

def build(out_dir):
    """Compiles the driver with the real mission_manager.cpp. Returns its path."""
    compiler = os.environ.get("CXX") or shutil.which("c++")
    if not compiler:
        raise RuntimeError("A C++17 compiler is required (set CXX or install c++).")
    exe = Path(out_dir) / "state_machine_driver"
    cmd = [compiler, "-std=c++17", "-Wall", "-Wextra", "-Werror",
           *[f"-I{p}" for p in INCLUDES], *map(str, SOURCES), "-o", str(exe)]
    result = subprocess.run(cmd, capture_output=True, text=True, timeout=120)
    if result.returncode:
        raise RuntimeError(f"driver compile failed:\n{result.stdout}{result.stderr}")
    return exe


class Result:
    """What the state machine did, parsed from the driver's output."""

    def __init__(self, output):
        self.rows = []         # every sample: dict t_ms, alt, max, speed, state, landed
        self.transitions = []  # every state change: dict from, to, t_ms, alt, max
        self.landed_at = None  # dict t_ms, alt, or None
        self.ok = {}           # command -> accepted (True/False), e.g. ok["ARM"]
        self.errors = []
        for line in output.splitlines():
            p = line.split()
            if not p:
                continue
            if p[0] == "ROW":
                self.rows.append({"t_ms": int(p[1]), "alt": float(p[2]), "max": float(p[3]),
                                  "speed": float(p[4]), "state": p[5], "landed": p[6] == "1"})
            elif p[0] == "STATE":
                self.transitions.append({"from": p[1], "to": p[2], "t_ms": int(p[3]),
                                         "alt": float(p[4]), "max": float(p[5])})
            elif p[0] == "LANDED":
                self.landed_at = {"t_ms": int(p[1]), "alt": float(p[2])}
            elif p[0] == "OK":
                self.ok[p[1]] = p[2] == "1"
            elif p[0] == "ERROR":
                self.errors.append(line)

    @property
    def final_state(self):
        return self.rows[-1]["state"] if self.rows else None

    @property
    def landed(self):
        return self.landed_at is not None

    def state_sequence(self):
        """States during the samples, in order: the state at the first sample,
        then each state entered. ARM/RESTORE changes happen before the samples,
        so they aren't listed (check result.ok["ARM"] instead)."""
        if not self.transitions:
            return [self.final_state] if self.final_state else []
        return [self.transitions[0]["from"]] + [t["to"] for t in self.transitions]

    def transition(self, to_state):
        """The first change into to_state, or None."""
        return next((t for t in self.transitions if t["to"] == to_state), None)


def run_commands(exe, lines):
    """Sends raw driver commands (see state_machine_driver.cpp). Returns a Result."""
    text = "\n".join(lines) + "\n"
    proc = subprocess.run([str(exe)], input=text, capture_output=True, text=True, timeout=60)
    if proc.returncode:
        raise RuntimeError(f"driver exited with {proc.returncode}: {proc.stderr}")
    return Result(proc.stdout)


def run_flight(exe, altitudes, dt_s=0.1, times_s=None, arm=True, setup=()):
    """Feeds altitudes (metres) as samples dt_s apart (or at times_s).

    arm   : send ARM first (IDLE -> LAUNCH_PAD), like on the pad
    setup : extra driver commands sent first, e.g. ["RESTORE APOGEE 0"]
    """
    lines = list(setup)
    if arm:
        lines.append("ARM")
    t0_ms = 1000
    for i, alt in enumerate(altitudes):
        t_ms = t0_ms + round((times_s[i] if times_s else i * dt_s) * 1000)
        lines.append(f"A {t_ms} {alt:.3f}")
    return run_commands(exe, lines)


# --------------------------------------------------------------------------
# Altitude files and the standard flight checks
# --------------------------------------------------------------------------

def load_altitude_file(path):
    """Returns (altitudes, times_s or None)."""
    alts, times = [], []
    for raw in Path(path).read_text(encoding="utf-8").splitlines():
        line = raw.split("#", 1)[0].strip()
        if not line:
            continue
        fields = [f.strip() for f in line.split(",")]
        try:
            values = [float(f) for f in fields]
        except ValueError:
            continue  # header line
        if len(values) >= 2:
            times.append(values[0])
            alts.append(values[1])
        else:
            alts.append(values[0])
    if not alts:
        raise ValueError(f"no altitudes found in {path}")
    if times and len(times) != len(alts):
        raise ValueError(f"{path}: mix of lines with and without times")
    return alts, (times or None)


def check_flight(result, altitudes):
    """Standard checks for a whole flight. Returns a list of failure messages."""
    failures = list(result.errors)
    if not result.ok.get("ARM", False):
        failures.append("ARM was refused")
    # ARM itself (IDLE -> LAUNCH_PAD) isn't a sample, so the sequence starts
    # at LAUNCH_PAD.
    seq = result.state_sequence()
    expected = FLIGHT_ORDER
    if seq != expected:
        failures.append(f"state sequence {seq}, expected {expected}")
    release = result.transition("PQ_RELEASE")
    if release and release["alt"] > 0.9 * release["max"] + 0.01:
        failures.append(f"released at {release['alt']:.1f} m, above 90 % of max "
                        f"{release['max']:.1f} m (C3)")
    peak = max(altitudes)
    if release and release["alt"] < 0.9 * peak - 10:
        failures.append(f"released at {release['alt']:.1f} m, more than 10 m below 90 % of "
                        f"the {peak:.1f} m peak")
    if not result.landed:
        failures.append("landing not detected")
    return failures


def main():
    ap = argparse.ArgumentParser(description="Run altitude data through the real state machine.")
    ap.add_argument("file", help="altitude file: 'alt' or 'time_s,alt' per line")
    ap.add_argument("--dt", type=float, default=0.1,
                    help="seconds between samples when the file has no times (default 0.1)")
    ap.add_argument("--rows", action="store_true", help="print every sample")
    ap.add_argument("--no-arm", action="store_true", help="don't send ARM first")
    args = ap.parse_args()

    alts, times = load_altitude_file(args.file)
    with tempfile.TemporaryDirectory(prefix="cansat-sm-") as tmp:
        exe = build(tmp)
        result = run_flight(exe, alts, dt_s=args.dt, times_s=times, arm=not args.no_arm)

    print(f"=== {Path(args.file).name}: {len(alts)} samples, peak {max(alts):.1f} m")
    if args.rows:
        print("    t_s     alt      max   speed  state")
        for r in result.rows:
            print(f"  {(r['t_ms'] - 1000) / 1000:6.1f} {r['alt']:7.1f} {r['max']:8.1f} "
                  f"{r['speed']:7.1f}  {r['state']}{' (landed)' if r['landed'] else ''}")
    for t in result.transitions:
        print(f"  {t['from']:>10} -> {t['to']:<10} at t={(t['t_ms'] - 1000) / 1000:6.1f} s  "
              f"alt {t['alt']:7.1f} m  max {t['max']:7.1f} m")
    if result.landed:
        print(f"  LANDED at t={(result.landed_at['t_ms'] - 1000) / 1000:.1f} s")

    failures = [] if args.no_arm else check_flight(result, alts)
    for f in failures:
        print(f"  FAIL: {f}")
    print("  PASS" if not failures else "  FAILED")
    sys.exit(1 if failures else 0)


if __name__ == "__main__":
    main()
