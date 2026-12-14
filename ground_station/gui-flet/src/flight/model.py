"""The only input to both the native dashboard and browser presentation."""

import math
import re
from bisect import bisect_right
from collections import deque
from dataclasses import dataclass, field, replace

from .telemetry import (
    GYRO,
    QUAT,
    VELOCITY,
    XYZ,
    ImportReport,
    Packet,
    next_stamp,
    read_flight,
    starts_new_flight,
)

PHASES = ("IDLE", "LAUNCH_PAD", "ASCENT", "APOGEE", "DESCENT", "PROBE_RELEASE", "PAYLOAD_RELEASE", "LANDED")
CONTAINER_PHASES = ("LAUNCH_PAD", "ASCENT", "APOGEE", "PQ_RELEASE")
Triple = tuple[float, float, float]
Fix = tuple[float, float]


def attitude(q) -> Triple | None:
    """Normalized scalar-first quaternion to roll/pitch/heading, degrees."""
    if not q or (norm := math.hypot(*q)) < 1e-10:
        return None
    w, x, y, z = [component / norm for component in q]
    bank = math.atan2(w * x + y * z, 0.5 - x * x - y * y)
    pitch = math.asin(max(-1, min(1, 2 * (w * y - z * x))))
    bearing = math.atan2(w * z + x * y, 0.5 - y * y - z * z)
    return math.degrees(bank), math.degrees(pitch), math.degrees(bearing) % 360


def gps_delta(a: Packet, b: Packet) -> Triple | None:
    if not a.gps or not b.gps or b.timeline - a.timeline < 1e-6:
        return None
    lat, lon = a.gps
    lat2, lon2 = b.gps
    scale = math.pi * 6371000 / (180 * (b.timeline - a.timeline))
    east = ((lon2 - lon + 180) % 360 - 180) * math.cos(math.radians((lat + lat2) / 2)) * scale
    z1, z2 = a.values["GPS_ALTITUDE"], b.values["GPS_ALTITUDE"]
    up = (z2 - z1) / (b.timeline - a.timeline) if None not in (z1, z2) else 0
    return east, (lat2 - lat) * scale, up


@dataclass(frozen=True, slots=True)
class Indicator:
    vector: Triple | None = None
    updated: float | None = None

    def sample(self, vector, now):
        if vector is None:
            return self
        if self.vector is not None and self.updated is not None and now - self.updated < 5:
            # Low-pass only the rendered arrow. Keep the raw channels for analysis.
            fraction = 1 - math.exp(-(now - self.updated) / 0.55)
            vector = tuple(a + fraction * (b - a) for a, b in zip(self.vector, vector))
        return Indicator(vector, now)

    def opacity(self, now):
        return 0 if self.updated is None else min(1, max(0, (5 - (now - self.updated)) / 3))


@dataclass(frozen=True, slots=True)
class Pose:
    angles: Triple | None = None
    integrated: Triple | None = None
    speed: Triple | None = None
    accel: Triple | None = None
    yaw_rate: float | None = None
    speed_source: str = ""
    speed_arrow: Indicator = Indicator()
    accel_arrow: Indicator = Indicator()
    yaw_arrow: Indicator = Indicator()

    def advance(self, previous: Packet | None, pkt: Packet):
        gyro = pkt.vector(GYRO)
        rotation = self.integrated
        if gyro:
            dt = min(1.0, pkt.timeline - previous.timeline) if previous else 0
            angles = rotation or (0, 0, 0)
            rotation = tuple((v + rate * dt + 180) % 360 - 180 for v, rate in zip(angles, gyro))
        orientation = attitude(pkt.vector(QUAT))
        velocity = gps_delta(previous, pkt) if previous else None
        source = "GPS" if velocity else "Telemetry"
        velocity = velocity or pkt.vector(VELOCITY)
        accel = pkt.vector(XYZ)
        yaw = pkt.values["GYRO_Y"]
        return Pose(
            orientation,
            rotation,
            velocity,
            accel,
            yaw,
            source if velocity else self.speed_source,
            self.speed_arrow.sample(velocity, pkt.timeline),
            self.accel_arrow.sample(accel, pkt.timeline),
            self.yaw_arrow.sample((0, 0, yaw) if yaw is not None else None, pkt.timeline),
        )


@dataclass(frozen=True, slots=True)
class PlotData:
    packets: tuple[Packet, ...] = ()
    count: int = 0
    trail: tuple[Fix, ...] = ()
    changes: tuple[tuple[float, str], ...] = ()
    pose: Pose = Pose()
    approach: tuple[Packet, ...] = ()
    current: Packet | None = None
    delayed: int = 0
    partial: int = 0
    fixes: int = 0

    @property
    def latest(self):
        return self.current or (self.packets[-1] if self.packets else None)


@dataclass(frozen=True, slots=True)
class Status:
    """A reply can update indicators without advancing the sample clock."""

    phase: str = "UNKNOWN"
    mode: str = ""
    control: str = ""
    cameras: tuple[bool | None, bool | None] = (None, None)
    calibration: str = "Unknown"

    def with_packet(self, pkt):
        fields = pkt.fields
        cams = self.cameras
        if fields.get("CAM_STATUS"):
            flags = int(fields["CAM_STATUS"])
            cams = (bool(flags & 1), bool(flags & 2))
        return replace(
            self,
            phase=fields["STATE"] or self.phase,
            cameras=cams,
            mode=fields["MODE"] or self.mode,
            control=fields.get("FLIGHT_CTRL") or self.control,
        )

    def with_reply(self, text):
        state = self
        if text.startswith("$E"):
            return self
        info = re.search(r"\{([^{}]+)\}", text)
        if info:
            parts = [v.strip() for v in info[1].split("|")]
            if len(parts) >= 2:
                state = replace(
                    state,
                    mode=parts[0],
                    phase=parts[1],
                    control=parts[2] if len(parts) >= 3 else state.control,
                )
        cameras = list(state.cameras)
        for index, value in re.findall(r"CAMERA\s*([12])\s*[:=]?\s*(ON|OFF)", text.upper()):
            cameras[int(index) - 1] = value == "ON"
        msg = text.lower()
        if "flight ctrl auto" in msg:
            state = replace(state, control="AUTONOMOUS")
        if "flight ctrl manu" in msg:
            state = replace(state, control="MANUAL")
        if "altitude calibrated" in msg:
            state = replace(state, calibration="Calibrated")
        return replace(state, cameras=tuple(cameras))


class Flight:
    """Mutable only in the producer. The UI gets an immutable cut of each flight."""

    def __init__(self, capacity=500):
        self.samples = deque(maxlen=capacity)
        self.count = 0
        self.trail = []
        self.changes = []
        self.status = Status()
        self.pose = Pose()
        self.approach = ()
        self.head = None
        self.fixes = self.delayed = self.partial = 0
        self._snapshot = None

    def _set_status(self, new, timestamp):
        if new.phase != self.status.phase:
            self.changes.append((timestamp, new.phase))
            self._snapshot = None
        self.status = new

    def reply(self, text):
        now = self.samples[-1].timeline if self.samples else 0
        self._set_status(self.status.with_reply(text), now)

    def needs_reset(self, pkt):
        return starts_new_flight(self.head, pkt)

    def add(self, pkt):
        if self.needs_reset(pkt):
            raise ValueError("A new flight must start at this packet")
        last = self.samples[-1].timeline if self.samples else None
        stamp = next_stamp(last, pkt.seconds)
        delayed = self.head is not None and (
            pkt.seconds < self.head.seconds
            or (pkt.seconds == self.head.seconds and pkt.serial < self.head.serial)
        )
        if delayed or stamp != pkt.seconds:
            pkt = replace(pkt, plot_s=stamp, delayed=delayed)
        self.samples.append(pkt)
        self.count += 1
        self.partial += bool(pkt.repaired)
        self._snapshot = None
        # Archive delayed frames in receive order, but never rewind the phase,
        # vehicle location, camera indicators or manual-control acknowledgement.
        if delayed:
            self.delayed += 1
            return
        self._set_status(self.status.with_packet(pkt), stamp)
        if pkt.gps and not self.approach:
            if len(self.trail) >= 4096:
                self.trail = self.trail[::2]
            self.trail.append(pkt.gps)
            self.fixes += 1
        if self.status.phase == "LANDED" and not self.approach:
            self.approach = tuple(self.samples)
        self.pose = self.pose.advance(self.head, pkt)
        self.head = pkt

    def freeze(self):
        if self._snapshot is None:
            self._snapshot = PlotData(
                tuple(self.samples),
                self.count,
                tuple(self.trail),
                tuple(self.changes),
                self.pose,
                self.approach,
                self.head,
                self.delayed,
                self.partial,
                self.fixes,
            )
        return self._snapshot


@dataclass(frozen=True, slots=True)
class Entry:
    time: str
    text: str
    error: bool = False
    repeats: int = 1


@dataclass(frozen=True, slots=True)
class Screen:
    flight: PlotData = field(default_factory=PlotData)
    status: Status = Status()
    connection: str = ""
    last_rx: float | None = None
    stopped: bool = False
    generation: int = 0
    recording_error: str = ""
    writing: bool = False
    target: Triple | None = None
    joystick: Triple | None = None
    forwarding: bool = False
    forward_epoch: int = 0
    ports: tuple[tuple[str, str], ...] = ()
    messages: tuple[Entry, ...] = ()
    responses: tuple[Entry, ...] = ()
    transfer: int | None = None
    pressure_count: int | None = None
    profile_info: str = ""
    pressure_locked: bool = False
    pressure_reference: str = "launch"
    rejected: int = 0
    replay: bool = False

    def signal(self, now, threshold):
        if self.replay:
            return "Read only", False
        if not self.connection:
            return "Disconnected", True
        if self.stopped:
            return "Stopped", False
        if self.last_rx is None:
            return "Waiting", False
        age = max(0, now - self.last_rx)
        if age >= threshold:
            return f"Stale · {age:.0f} s", True
        return f"{age:.1f} s ago", False


class Player:
    def __init__(self, packets, capacity=500, label="Demo", report=None):
        self.capacity = capacity
        self.rate = 1
        self.generation = 0
        self.load(packets, label, report)

    def load_csv(self, text, label):
        report = ImportReport()
        self.load(read_flight(text, report=report), label, report)

    def load(self, packets, label, report=None):
        if not packets:
            raise ValueError("Empty flight")
        self.label = label
        self.packets = packets
        self.report = report or ImportReport()
        self.stamps = []
        stamp = None
        for packet in packets:
            stamp = next_stamp(stamp, packet.seconds)
            self.stamps.append(stamp)
        self.start, self.finish = self.stamps[0], self.stamps[-1]
        self.flight = Flight(self.capacity)
        self.generation += 1
        self.seek(self.start)

    def _go(self, time_s):
        self.position = max(self.start, min(self.finish, time_s))
        new_count = bisect_right(self.stamps, self.position)
        if new_count < self.flight.count:
            self.flight = Flight(self.capacity)
            # Only loading another recording replaces the timeline. Rebuilding
            # the slider on backward seeks cancels an in-progress touch drag.
        for pkt in self.packets[self.flight.count : new_count]:
            self.flight.add(pkt)

    def seek(self, time_s):
        self.running = False
        self._go(time_s)

    def step(self, by):
        index = min(len(self.stamps) - 1, max(0, self.flight.count - 1 + by))
        self.seek(self.stamps[index])

    def toggle(self):
        if self.position >= self.finish:
            self.seek(self.start)
        self.running = not self.running

    def elapse(self, delta_s):
        if self.running:
            self._go(self.position + max(0, delta_s) * self.rate)
            if self.position == self.finish:
                self.running = False

    def snapshot(self):
        return Screen(
            self.flight.freeze(),
            self.flight.status,
            connection="Replay",
            generation=self.generation,
            replay=True,
            rejected=self.report.skipped,
        )
