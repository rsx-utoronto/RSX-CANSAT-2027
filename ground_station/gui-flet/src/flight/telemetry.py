"""Wire and file adapters. Column names here are part of the receiver's CSV contract."""

import csv
import io
import math
import re
from dataclasses import dataclass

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


def decode(row: list[str]) -> Packet:
    fields = [v.strip() for v in row]
    identity = fields[0] if fields else ""
    if re.fullmatch(r"[0-9]+C", identity):
        if len(fields) != len(CONTAINER):
            raise ValueError("Expected a 13-column container record")
        schema = CONTAINER
    elif re.fullmatch(r"[0-9]+", identity):
        # Some older radios end at CMD_ECHO, before the two camera bits.
        if not len(PREFIX) - 1 <= len(fields) <= len(RECEIVER):
            raise ValueError(f"Unexpected payload column count: {len(fields)}")
        schema = RECEIVER if len(fields) == len(RECEIVER) else RADIO
    else:
        raise ValueError("Unrecognized telemetry source")

    raw = dict(zip(schema, fields))
    if not re.fullmatch(r"[0-9]{1,20}", raw["PACKET_COUNT"]):
        raise ValueError("Invalid packet counter")
    time_s = mission_seconds(raw["MISSION_TIME"])
    values = {k: numeric(raw.get(k)) for k in MEASUREMENTS}
    if schema is CONTAINER:
        values.update(VOLTAGE=numeric(raw["BATT_V"]), CURRENT=numeric(raw["BATT_I"]))
    elif values["PRESSURE"] is not None:
        # Legacy payload sends kPa, container sends Pa. All calculations use Pa.
        values["PRESSURE"] *= 1000
    if raw.get("CAM_STATUS") and not re.fullmatch(r"[0-9]{1,3}", raw["CAM_STATUS"]):
        raise ValueError("Invalid camera flags")
    return Packet(identity, time_s, int(raw["PACKET_COUNT"]), raw, values)


def decode_line(text: str) -> Packet:
    return decode(text.split(","))


def read_flight(text: str) -> list[Packet]:
    """Decode one recording atomically, without counting receiver notes as packets."""
    try:
        return _read_rows(csv.reader(io.StringIO(text.lstrip("\ufeff")), strict=True))
    except csv.Error as exc:
        raise ValueError(f"Invalid CSV: {exc}") from exc


def _read_rows(rows):
    records = []
    header = None
    schema = None
    for i, row in enumerate(rows, start=1):
        if not row or not any(v.strip() for v in row):
            continue
        first = row[0].strip()
        if first.startswith(("#", "$")):
            continue
        if first.upper() in ("TEAM_ID", "ID"):
            header = [column.strip().upper() for column in row]
            schema = CONTAINER if first.upper() == "ID" else RECEIVER
            if (
                len(header) != len(set(header))
                or not set(header).issubset(schema)
                or not {"MISSION_TIME", "PACKET_COUNT", "STATE", "ALTITUDE"}.issubset(header)
            ):
                raise ValueError(f"CSV row {i}: unexpected column names")
            continue
        try:
            # Name the channels before decoding. An older receiver CSV can have
            # PACKET_RECV where the wire format has FLIGHT_CTRL.
            if header:
                if len(row) != len(header):
                    raise ValueError("Row does not match the CSV header")
                fields = dict(zip(header, row))
                row = [fields.get(name, "") for name in schema]
            if not first and len(row) > 21 and row[21].lstrip().startswith("$"):
                continue
            pkt = decode(row)
            if records and (pkt.identity != records[0].identity or pkt.seconds < records[-1].seconds):
                raise ValueError("Split flights at a source change or mission clock reset")
        except (ValueError, OverflowError) as exc:
            raise ValueError(f"CSV row {i}: {exc}") from exc
        records.append(pkt)
    if not records:
        raise ValueError("No telemetry in this recording")
    return records
