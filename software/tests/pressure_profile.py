"""Reading simulated-pressure profile files, shared by every test that uses one
(replay_mission.py on the PC, container_sim_flight.py on a board).

Accepted file format (a superset of the SIMP command files seen so far):
  * text after '#' on a line is a comment; blank lines are ignored
  * each remaining line holds one pressure in Pa as its LAST comma-separated
    field, e.g. "CMD,$,SIMP,93948", "93948" or "12.0,93948"
  * a line whose last field isn't a number (e.g. a CSV header) is skipped

The real 2027 judges' file isn't out yet. If its format differs, change
load_pressure_profile() here and both tests follow.
"""

from pathlib import Path


def load_pressure_profile(path):
    """Returns the pressures in Pa (ints), in file order, one per second."""
    pressures = []
    for raw in Path(path).read_text(encoding="utf-8").splitlines():
        line = raw.split("#", 1)[0].strip()
        if not line:
            continue
        last = line.split(",")[-1].strip()
        try:
            pressures.append(round(float(last)))
        except ValueError:
            continue  # header or other text
    if not pressures:
        raise ValueError(f"no pressures found in {path}")
    return pressures


def pressure_to_altitude(pa, ground_pa):
    """Same barometric formula as SensorManager::pressureToAltitude()."""
    return 44330.0 * (1.0 - (pa / ground_pa) ** (1.0 / 5.255))


def altitude_to_pressure(alt_m, ground_pa):
    """Inverse of pressure_to_altitude()."""
    return ground_pa * (1.0 - alt_m / 44330.0) ** 5.255
