"""A deterministic simulated peer, exercising the same text interface as a port."""

from collections import deque

from flight.demo import frame, height, phase

from .wire import RELEASES


def default_profile():
    return tuple(round(101325 * (1 - height(i) / 44330) ** 5.255) for i in range(56))


class Simulator:
    name = "SIM"

    def __init__(self, team):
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
        self.pressure = None
        self.initial_pressure = None
        self.altitude = 0.0
        self.airborne = False
        self.cameras = 0
        self.control = "AUTONOMOUS"
        self.echo = "NONE"
        self.log = deque(maxlen=2000)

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
            self.airborne = False
            self.altitude = 0.0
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
                note = "SIM_START"
            elif value in ("ENABLE", "DISABLE"):
                self.mode = "S" if value == "ENABLE" else "F"
                self.pressure = self.initial_pressure = None
                self.altitude, self.airborne = 0.0, False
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
        altitude = None
        if self.mode == "S" and self.pressure is None:
            altitude, self.state = 0.0, "LAUNCH_PAD"
        elif self.pressure is not None:
            altitude = max(0, 44330 * (1 - (self.pressure / self.initial_pressure) ** 0.1903))
            difference = altitude - self.altitude
            if altitude < 0.5:
                self.state = "LANDED" if self.airborne else "LAUNCH_PAD"
            else:
                self.airborne = True
                self.state = (
                    "APOGEE" if abs(difference) < 0.1 else ("ASCENT" if difference > 0 else "DESCENT")
                )
            self.altitude = altitude
        line = frame(
            t,
            self.team,
            pressure_pa=self.pressure,
            altitude_m=altitude,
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
