"""Translate explicit operator intents into the 2026 command vocabulary."""

import math
from dataclasses import dataclass
from datetime import UTC, datetime

from flight.telemetry import hms

SERVOS = ("Nosecone", "Container", "Elevator", "Aileron", "Egg")
RELEASES = ("Nosecone release", "CPL release", "Wing deployment", "Egg release")
JOYSTICK_BUTTONS = (3, 2, 0, 1, 0, 1)
SENSORS = {
    "Accelerometer": "ACCE",
    "Time of flight": "TOF",
    "Magnetometer": "MAG",
    "Gyroscope": "GYRO",
    "Next step": "NEXT",
}
SIMPLE = {
    "ping": "TEST",
    "reset_processor": "RST",
    "log": "LOG",
    "altimeter": "CAL",
    "start": "CX,ON",
    "stop": "CX,OFF",
    "camera_status": "MEC,CAMERA_STATUS:X",
}


@dataclass(frozen=True)
class Request:
    generation: int
    action: str
    args: tuple = ()
    selected: bool = True


def choice(value, allowed):
    if value not in allowed:
        raise ValueError(f"Select one of: {', '.join(map(str, allowed))}")
    return value


def integer(value, lo, hi, label):
    try:
        n = int(str(value).strip())
        if lo <= n <= hi:
            return n
    except ValueError:
        pass
    raise ValueError(f"{label} must be a whole number from {lo} to {hi}")


def coordinates(lat, lon, radius):
    y, x, r = float(lat), float(lon), float(radius)
    if not (-90 <= y <= 90 and -180 <= x <= 180 and math.isfinite(r) and r > 0):
        raise ValueError("Latitude ±90, longitude ±180, radius greater than zero")
    return y, x, r


def encode(team, action, args=(), *, ids="numeric", utc=None):
    if action == "custom":
        raw = args[0].strip()
        if not raw or not raw.isascii() or not raw.isprintable():
            raise ValueError("Enter one printable ASCII line")
        return raw
    if action in SIMPLE:
        payload = SIMPLE[action]
    elif action == "time":
        source = choice(args[0], ("GPS", "UTC"))
        now = utc or datetime.now(UTC)
        payload = "ST," + (
            "GPS" if source == "GPS" else hms(now.hour * 3600 + now.minute * 60 + now.second)
        )
    elif action == "calibrate":
        payload = "CAL2," + choice(args[0], SENSORS.values())
    elif action == "gps":
        payload = "GPS," + "|".join(map(str, coordinates(*args)))
    elif action == "mode":
        payload = "SIM," + choice(args[0], ("ENABLE", "ACTIVATE", "DISABLE"))
    elif action == "pressure":
        payload = f"SIMP,{integer(args[0], 1, 999999, 'Pressure in Pa')}"
    elif action == "control":
        payload = "FLIGHT_CTRL," + choice(args[0], ("AUTONOMOUS", "MANUAL"))
    elif action == "servo":
        channel = integer(args[0], 0, 4, "Servo")
        low, high = {3: (-60, 60), 4: (-55, 90)}.get(channel, (-90, 90))
        angle = integer(args[1], low, high, "Angle")
        payload = f"MEC,SERVO:{channel}|{angle}"
    elif action == "dc":
        payload = f"MEC,DC:{integer(args[0], -2147483648, 2147483647, 'DC input')}"
    elif action == "camera":
        n = integer(args[0], 1, 2, "Camera")
        payload = "MEC,CAM:" + (f"CAMERA{n}" if ids == "labels" else str(n))
    elif action == "release":
        n = integer(args[0], 0, 3, "Device")
        payload = "MEC,REL:" + (RELEASES[n].upper() if ids == "labels" else str(n))
    elif action == "axis":
        name = choice(args[0], ("ROL", "PIT", "YAW"))
        value = float(args[1])
        if not -1 <= value <= 1:
            raise ValueError("Joystick travel outside ±1")
        payload = f"MAN,{name}:{value}"
    else:
        raise ValueError(f"Unknown operation: {action}")
    return f"CMD,{team},{payload}"


def load_profile(text, team):
    """Import competition SIMP files or one pressure in pascals per line."""
    data = []
    for n, raw in enumerate(text.splitlines(), 1):
        body = raw.split("#", 1)[0].strip()
        if not body:
            continue
        pieces = [x.strip() for x in body.split(",")]
        if len(pieces) != 1 and pieces[:-1] != ["CMD", team, "SIMP"]:
            raise ValueError(f"Wrong team or invalid SIMP record at line {n}")
        data.append(integer(pieces[-1], 1, 999999, f"Pressure at line {n}"))
    if not data:
        raise ValueError("Empty pressure profile")
    return tuple(data)
