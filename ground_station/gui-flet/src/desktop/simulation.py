"""A deterministic simulated peer, exercising the same text interface as a port."""

import math
from collections import deque

from flight.demo import frame, height, phase

from .wire import RELEASES


def default_profile():
    return tuple(round(101325 * (1 - height(i) / 44330) ** 5.255) for i in range(56))


def rehearsal_profile():
    """Independent 156-second high-altitude rehearsal; not a recorded flight."""
    samples = []
    for t in range(156):
        climb = 340 * (1 - math.cos(math.pi * min(1, max(0, (t - 18) / 12))))
        drop = 14 * min(30, max(0, t - 30)) + 5 * max(0, t - 60)
        altitude = 600 + max(0, climb - drop)
        samples.append(round(101325 * (1 - altitude / 44330) ** 5.255))
    return tuple(samples)


def barometric_height(pressure_pa, datum_pa):
    return 44330 * (1 - (pressure_pa / datum_pa) ** (1 / 5.255))


class Simulator:
    name = "SIM"

    def __init__(self, team, reference="launch"):
        self.reference = reference
        self.team = team
        self.queue = deque()
        self.sent = deque(maxlen=10000)
        self._reset()

    def _reset(self):
        self.calibrated = False
        self.start = None
        self.tick = 0
        self.mode = "F"
        self.state = "IDLE"
        self._reset_motion()
        self.cameras = 0
        self.control = "AUTONOMOUS"
        self.echo = "NONE"
        self.log = deque(maxlen=2000)

    def _reset_motion(self):
        self.pressure = self.initial_pressure = None
        self.altitude = None
        self.vertical_mps = self.air_time = self.stable = 0
        self.airborne = self.descending = self.landed = False

    def _pressure_frame(self):
        if self.pressure is None:
            self.state = "LAUNCH_PAD"
            return 0.0, None, (0, 0, 0)
        absolute = barometric_height(self.pressure, 101325)
        height_agl = barometric_height(self.pressure, self.initial_pressure)
        altitude = absolute if self.reference == "sea_level" else height_agl
        # The simulated peer emits exactly one sample per mission second,
        # including on slow host ticks. The initial pressure is not a jump.
        velocity = 0 if self.altitude is None else altitude - self.altitude
        accel = velocity - self.vertical_mps
        self.altitude, self.vertical_mps = altitude, velocity
        self.airborne |= height_agl >= 0.5
        self.descending |= self.airborne and velocity < -0.25
        self.stable = self.stable + 1 if abs(velocity) <= 0.25 else 0
        # A plateau above the launch site is not necessarily apogee. Allow
        # modest differences in pad and touchdown elevation after a descent.
        self.landed |= self.airborne and (
            height_agl < 0.5 or (self.descending and height_agl <= 5 and self.stable >= 3)
        )
        if self.landed:
            self.state = "LANDED"
        elif not self.airborne:
            self.state = "LAUNCH_PAD"
        else:
            self.air_time += 1
            if velocity > 0.25:
                self.state = "ASCENT"
            elif self.descending:
                self.state = "DESCENT"
            else:
                self.state = "APOGEE"
        return altitude, absolute, (self.air_time, velocity, accel)

    @property
    def ready(self):
        # A pressure rehearsal supplies its own initial reference pressure.
        return self.calibrated or self.mode == "S"

    def write(self, text, now):
        self.sent.append(text)
        fields = text.split(",", 3)
        if len(fields) < 3 or fields[:2] != ["CMD", self.team]:
            self.queue.append("$E MSG:Unrecognized message or team")
            return
        op = fields[2]
        value = fields[3] if len(fields) > 3 else ""
        self.echo = op + (":" + value.replace(",", "") if value else "")
        note = None
        if op == "CAL":
            self.calibrated = True
            self.state = "LAUNCH_PAD"
            note = "Altitude calibrated"
        elif op == "CX" and value == "ON":
            if not self.ready:
                self.queue.append("$E MSG:Calibrate altitude before starting")
                return
            self.tick, self.start = 0, now
            self.state = "LAUNCH_PAD"
            self._reset_motion()
            self.log.clear()
            note = "Telemetry started"
        elif op == "CX" and value == "OFF":
            self.start = None
            self.state = "IDLE"
            note = "Telemetry stopped"
        elif op == "SIM":
            if value == "ACTIVATE":
                if self.mode != "S":
                    self.queue.append("$E MSG:Enable simulation first")
                    return
                self._reset_motion()
                note = "SIM_START"
            elif value in ("ENABLE", "DISABLE"):
                self.mode = "S" if value == "ENABLE" else "F"
                self._reset_motion()
                note = "Simulation " + value.lower()
            else:
                self.queue.append("$E MSG:Unknown simulation option")
        elif op == "SIMP" and self.mode == "S":
            if value.isdigit() and len(value) <= 6 and int(value) > 0:
                self.pressure = int(value)
                if self.initial_pressure is None:
                    self.initial_pressure = self.pressure
        elif op == "TEST":
            note = f"Link OK {{{self.mode}|{self.state}|{self.control}}}"
        elif op == "MEC":
            if value in ("CAMERA1:X", "CAMERA2:X"):
                self.cameras ^= int(value[6])
            elif value in ("CAM:1", "CAM:2", "CAM:CAMERA1", "CAM:CAMERA2"):
                self.cameras ^= int(value[-1])
            if value.startswith("CAM"):
                status = {"CAMERA1_STAT:X": (1,), "CAMERA2_STAT:X": (2,)}
                note = " · ".join(
                    f"CAMERA{i} " + ("ON" if self.cameras & i else "OFF") for i in status.get(value, (1, 2))
                )
            else:
                if value in ("PROBE:X", "REL:1", "REL:" + RELEASES[1].upper()):
                    self.state = "PROBE_RELEASE"
                elif value in ("PAYLOAD:X", "REL:3", "REL:" + RELEASES[3].upper()):
                    self.state = "PAYLOAD_RELEASE"
                note = f"Simulated {value} {{{self.mode}|{self.state}}}"
        elif op == "FLIGHT_CTRL":
            self.control = value
            note = f"Flight ctrl {value.lower()}"
        elif op == "LOG":
            self.queue.extend(("$LOGFILE:BEGIN", *self.log, "$LOGFILE:END"))
        elif op == "RST":
            self._reset()
            note = "Simulator reset {F|IDLE|AUTONOMOUS}"
        elif op in ("GPS", "CAL2", "ST"):
            note = f"{op} accepted: {value}"
        elif op != "MAN":
            self.queue.append("$E MSG:Unknown simulator operation")
        if note is not None:
            self.queue.append("$ MSG:" + note)

    def read(self, now):
        if self.queue:
            return [self.queue.popleft() for _ in range(min(len(self.queue), 32))]
        if self.start is None or now < self.start + self.tick:
            return []
        t = self.tick
        self.tick += 1
        self.state = phase(t)
        altitude = motion = gps_altitude = None
        if self.mode == "S":
            altitude, gps_altitude, motion = self._pressure_frame()
        line = frame(
            t,
            self.team,
            pressure_pa=self.pressure,
            altitude_m=altitude,
            motion=motion,
            gps_altitude_m=gps_altitude,
            stage=self.state,
            mode=self.mode,
            cameras=self.cameras,
            control=self.control,
            echo=self.echo,
        )
        self.log.append(line)
        return [line]

    def close(self):
        self.queue.clear()
        self.start = None
