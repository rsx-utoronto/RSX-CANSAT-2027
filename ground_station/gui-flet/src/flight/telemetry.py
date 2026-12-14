"""Wire and file adapters. Column names here are part of the receiver's CSV contract."""

import csv
import io
import math
import re
from dataclasses import dataclass
from itertools import pairwise

# The ground receiver inserts a local counter; it is not part of a radio packet.
PREFIX = (
    "TEAM_ID",
    "MISSION_TIME",
    "PACKET_COUNT",
    "MODE",
    "STATE",
    "ALTITUDE",
    "TEMPERATURE",
    "PRESSURE",
    "VOLTAGE",
    "CURRENT",
    "GYRO_R",
    "GYRO_P",
    "GYRO_Y",
    "ACCEL_R",
    "ACCEL_P",
    "ACCEL_YAW",
    "GPS_TIME",
    "GPS_ALTITUDE",
    "GPS_LATITUDE",
    "GPS_LONGITUDE",
    "GPS_SATS",
    "CMD_ECHO",
    "CAM_STATUS",
)
EXTENSION = (
    "FLIGHT_CTRL",
    "QUATERNION_W",
    "QUATERNION_X",
    "QUATERNION_Y",
    "QUATERNION_Z",
    "VELOCITY_X",
    "VELOCITY_Y",
    "VELOCITY_Z",
    "ACCEL_X",
    "ACCEL_Y",
    "ACCEL_Z",
)
RADIO = PREFIX + EXTENSION
RECEIVER = PREFIX + ("PACKET_RECV",) + EXTENSION
CONTAINER = (
    "ID",
    "MISSION_TIME",
    "PACKET_COUNT",
    "COMMAND_COUNT",
    "MODE",
    "ALTITUDE",
    "PRESSURE",
    "TEMPERATURE",
    "BATT_V",
    "BATT_I",
    "MECH_STATE",
    "STATE",
    "CMD_ECHO",
)

XYZ = ("ACCEL_X", "ACCEL_Y", "ACCEL_Z")
GYRO = ("GYRO_R", "GYRO_P", "GYRO_Y")
ANGULAR = ("ACCEL_R", "ACCEL_P", "ACCEL_YAW")
VELOCITY = ("VELOCITY_X", "VELOCITY_Y", "VELOCITY_Z")
QUAT = ("QUATERNION_W", "QUATERNION_X", "QUATERNION_Y", "QUATERNION_Z")
MEASUREMENTS = (
    "ALTITUDE",
    "TEMPERATURE",
    "PRESSURE",
    "VOLTAGE",
    "CURRENT",
    "GPS_LATITUDE",
    "GPS_LONGITUDE",
    "GPS_ALTITUDE",
    *XYZ,
    *GYRO,
    *ANGULAR,
    *VELOCITY,
    *QUAT,
)


def mission_seconds(value: str) -> float:
    parts = value.split(":")
    if len(parts) == 3:
        hours, minutes, seconds = parts
        if not (hours.isdigit() and minutes.isdigit() and int(minutes) < 60 and 0 <= float(seconds) < 60):
            raise ValueError("Invalid time of flight")
        result = int(hours) * 3600 + int(minutes) * 60 + float(seconds)
    else:
        result = float(value)
    if not math.isfinite(result) or not 0 <= result < 1e10:
        raise ValueError("Invalid mission time")
    return result


def hms(seconds: float) -> str:
    hours, rest = divmod(int(seconds), 3600)
    return f"{hours:02}:{rest // 60:02}:{rest % 60:02}"


def numeric(raw):
    if not raw:
        return None
    value = float(raw)
    if not math.isfinite(value) or abs(value) > 1e20:
        raise ValueError(f"Invalid sensor value: {raw[:30]}")
    return value


@dataclass(frozen=True, slots=True)
class Packet:
    identity: str
    seconds: float
    serial: int
    fields: dict[str, str]
    values: dict[str, float | None]

    repaired: tuple[str, ...] = ()
    plot_s: float | None = None
    delayed: bool = False

    @property
    def timeline(self):
        """Monotone display coordinate; never emitted as a measurement or mission time."""
        return self.seconds if self.plot_s is None else self.plot_s

    @property
    def container(self):
        return self.identity.endswith("C")

    @property
    def gps(self):
        lat = self.values["GPS_LATITUDE"]
        lon = self.values["GPS_LONGITUDE"]
        if lat is not None and lon is not None and abs(lat) <= 90 and abs(lon) <= 180:
            return lat, lon
        return None

    def vector(self, columns):
        components = tuple(self.values[key] for key in columns)
        return None if None in components else components

    def csv_row(self, received):
        if self.container:
            return [self.fields[name] for name in CONTAINER]
        return [str(received) if name == "PACKET_RECV" else self.fields.get(name, "") for name in RECEIVER]


def starts_new_flight(previous: Packet | None, pkt: Packet) -> bool:
    """Allow one second of reordering; distinguish a restart from an old sample."""
    if previous is None:
        return False
    if pkt.identity != previous.identity:
        return True
    back = previous.seconds - pkt.seconds
    return back > 1 or (back > 0 and pkt.seconds == 0 and pkt.serial <= 1 < previous.serial)


def next_stamp(previous: float | None, mission: float) -> float:
    """Use a nominal 4 Hz slot for collisions, without rewriting the radio clock.

    Subdivide the rest of the second for extra arrivals. This is deliberately
    causal so play, partial seeks and live plotting use exactly the same Xs.
    """
    if previous is None or mission > previous:
        return mission
    room = math.floor(previous) + 1 - previous
    return previous + max(0.0001, min(0.25, room / 2))


def _layout(fields, wire):
    identity = fields[0] if fields else ""
    if re.fullmatch(r"[0-9]+C", identity):
        if len(fields) != len(CONTAINER):
            raise ValueError("Expected a 13-column container record")
        return CONTAINER
    if not re.fullmatch(r"[0-9]+", identity):
        raise ValueError("Unrecognized telemetry source")
    # Only a file can have a receiver counter. A blank last acceleration is
    # meaningful: do not strip trailing separators indiscriminately.
    if len(fields) == len(RECEIVER):
        if not wire and re.fullmatch(r"[0-9]{1,20}", fields[len(PREFIX)]):
            return RECEIVER
        if not fields[-1]:
            fields.pop()
    if not 6 <= len(fields) <= len(RADIO):
        raise ValueError(f"Unexpected payload column count: {len(fields)}")
    return RADIO


def decode(row: list[str], *, wire=False, recover=False, schema=None) -> Packet:
    fields = [v.strip() for v in row]
    actual = _layout(fields, wire) if schema is None else schema
    raw = dict(zip(actual, fields))
    identity = raw["TEAM_ID" if actual is not CONTAINER else "ID"]
    if not re.fullmatch(r"[0-9]+C" if actual is CONTAINER else r"[0-9]+", identity):
        raise ValueError("Unrecognized telemetry source")
    if not re.fullmatch(r"[0-9]{1,20}", raw["PACKET_COUNT"]):
        raise ValueError("Invalid packet counter")
    time_s = mission_seconds(raw["MISSION_TIME"])
    if raw.get("PACKET_RECV") and not re.fullmatch(r"[0-9]{1,20}", raw["PACKET_RECV"]):
        raise ValueError("Invalid receiver counter")
    if raw.get("FLIGHT_CTRL") and not re.fullmatch(r"[a-zA-Z][\w -]*", raw["FLIGHT_CTRL"]):
        raise ValueError("Ambiguous control/receiver columns")
    if actual is RADIO and len(fields) < len(PREFIX) - 1 and not (raw.get("MODE") and raw.get("STATE")):
        raise ValueError("Incomplete payload prefix")
    raw.setdefault("CMD_ECHO", "")
    repaired = []
    values = {}
    for name in MEASUREMENTS:
        source = name
        if actual is CONTAINER:
            source = {"VOLTAGE": "BATT_V", "CURRENT": "BATT_I"}.get(name, name)
        try:
            values[name] = numeric(raw.get(source))
        except (ValueError, OverflowError):
            if not recover:
                raise
            repaired.append(source)
            raw[source] = ""
            values[name] = None
    if actual is not CONTAINER and values["PRESSURE"] is not None:
        # Legacy payload sends kPa, container sends Pa. All calculations use Pa.
        values["PRESSURE"] *= 1000
    for key in ("CAM_STATUS", "GPS_SATS"):
        if not raw.get(key):
            continue
        if re.fullmatch(r"[0-9]{1,3}(?:\.0+)?", raw[key]):
            raw[key] = str(int(float(raw[key])))
        elif recover:
            repaired.append(key)
            raw[key] = ""
        else:
            raise ValueError(f"Invalid {key}")
    return Packet(identity, time_s, int(raw["PACKET_COUNT"]), raw, values, tuple(repaired))


def decode_line(text: str, *, recover=False) -> Packet:
    """Live 2026 payload or 2027 container. Never auto-detect a receiver CSV."""
    return decode(text.split(","), wire=True, recover=recover)


@dataclass
class ImportReport:
    skipped: int = 0
    repaired: int = 0
    delayed: int = 0
    first_issue: str = ""

    def issue(self, i, reason):
        if not self.first_issue:
            self.first_issue = f"CSV row {i}: {reason}"

    def summary(self):
        return " · ".join(
            f"{n} {name}"
            for name, n in (("skipped", self.skipped), ("partial", self.repaired), ("late", self.delayed))
            if n
        )


def read_flight(text: str, *, report: ImportReport | None = None) -> list[Packet]:
    """Opt in to skipping isolated corrupt rows by collecting an import report.

    Source changes, broken headers and clock resets remain atomic failures.
    Parse one physical line at a time: radio data never spans multiple lines.
    """
    records = []
    header = None
    schema = None
    high = None
    for i, line in enumerate(io.StringIO(text.lstrip("\ufeff")), start=1):
        if not line.strip() or line.lstrip().startswith(("#", "$")):
            continue
        try:
            row = next(csv.reader([line], strict=True))
        except csv.Error as exc:
            if report is None:
                raise ValueError(f"Invalid CSV: {exc}") from exc
            report.skipped += 1
            report.issue(i, str(exc))
            continue
        if not row or not any(v.strip() for v in row):
            continue
        first = row[0].strip()
        if first.upper() in ("TEAM_ID", "ID"):
            header = [column.strip().upper() for column in row]
            if header[-1] == "":
                header.pop()
            schema = CONTAINER if first.upper() == "ID" else RECEIVER
            if (
                len(header) != len(set(header))
                or not set(header).issubset(schema)
                or not {"MISSION_TIME", "PACKET_COUNT", "STATE", "ALTITUDE"}.issubset(header)
            ):
                raise ValueError(f"CSV row {i}: unexpected column names")
            continue
        try:
            if header:
                if len(row) == len(header) + 1 and not row[-1].strip():
                    row.pop()
                if len(row) != len(header):
                    raise ValueError("Row does not match the CSV header")
                fields = dict(zip(header, row))
                row = [fields.get(name, "") for name in schema]
            if not first and len(row) > 21 and row[21].lstrip().startswith("$"):
                continue
            pkt = decode(row, schema=schema, recover=True)
        except (ValueError, OverflowError) as exc:
            if report is None:
                raise ValueError(f"CSV row {i}: {exc}") from exc
            report.skipped += 1
            report.issue(i, str(exc))
            continue
        if starts_new_flight(high, pkt):
            raise ValueError(f"CSV row {i}: split flights at a source change or mission clock reset")
        if high and pkt.seconds < high.seconds:
            if report is not None:
                report.delayed += 1
        else:
            high = pkt
        if pkt.repaired and report is not None:
            report.repaired += 1
            report.issue(i, "Missing " + ", ".join(pkt.repaired))
        records.append(pkt)
    if not records:
        raise ValueError("No telemetry in this recording")
    if len(records) > 1 and all(a.seconds > b.seconds for a, b in pairwise(records)):
        raise ValueError("Recording is in reverse order")
    return records
