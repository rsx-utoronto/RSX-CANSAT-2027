"""One station worker handles all device I/O. Only snapshots cross to Flet."""

import queue
import threading
import time
from dataclasses import replace
from datetime import UTC, datetime
from pathlib import Path

from flight.model import Entry, Flight, Screen
from flight.telemetry import decode_line

from .devices import BadFrame, Radio, Stick, clean_axes, detect_ports
from .journal import Journal
from .simulation import Simulator, default_profile, rehearsal_profile
from .wire import Request, coordinates, encode, integer, load_profile

SIM = ("SIM", "Built-in simulator")


class Station:
    def __init__(self, options, *, clock=time.monotonic, open_radio=Radio, find_ports=detect_ports):
        self.cfg = options
        self.clock = clock
        self.open_radio = open_radio
        self.find_ports = find_ports
        self.ports = (SIM,)
        self.link = None
        self.session = 0
        self.flight = Flight(options.capacity)
        self.recorder = Journal(options.output)
        self.stopped = False
        self.last_rx = None
        self.rejected = 0
        self.target = None
        self.transfer = None
        self.events = []
        self.replies = []
        self._history = None
        self.axes = None
        self.sensitivity = 0.05
        self.interval = 0.020
        self.forward = False
        self.forward_epoch = 0
        self._sent_axes = [None] * 3
        self.profile = ()
        self.profile_name = "Unavailable"
        self.reference = options.pressure_reference
        self.stop_profile()
        self.note("Station ready · all log times in UTC")
        try:
            self.select_profile(options.profile or "demo", self.reference)
        except (ValueError, OSError) as exc:
            self.note(f"Pressure profile unavailable: {exc}", error=True)

    def select_profile(self, path, reference):
        if self.awaiting_pressure or self.profile_index is not None:
            raise ValueError("Disable pressure streaming before changing the profile")
        if reference not in ("launch", "sea_level"):
            raise ValueError("Select an altitude reference")
        if path == "demo":
            samples, name = default_profile(), "Demo"
        elif path == "rehearsal":
            samples, name = rehearsal_profile(), "Rehearsal"
        elif path == "current":
            samples, name = self.profile, self.profile_name
        else:
            file = Path(path)
            if file.stat().st_size > 4 * 1024 * 1024:
                raise ValueError("Pressure file exceeds 4 MiB")
            samples = load_profile(file.read_text(encoding="utf-8-sig"), self.cfg.team)
            name = file.name
        self.profile, self.profile_name, self.reference = samples, name, reference
        if isinstance(self.link, Simulator):
            self.link.reference = reference
        self.note(f"Pressure profile · {name} · {len(samples)} samples · SIM: {reference}")

    def note(self, message, *, error=False, inbound=False, persist=True):
        if self.link and persist:
            kind = "RX" if inbound else ("TX" if message.startswith("TX  ") else "Station")
            self._save(self.recorder.activity, kind, message, error)
        entries = self.replies if inbound else self.events
        when = datetime.now(UTC).strftime("%H:%M:%S.%f")[:-3]
        repeated = 1
        if entries and entries[-1].text == message and entries[-1].error == error:
            repeated += entries.pop().repeats
        entries.append(Entry(when, message, error, repeated))
        self._history = None

    def snapshot(self):
        if self._history is None:
            self._history = tuple(self.events), tuple(self.replies)
        return Screen(
            flight=self.flight.freeze(),
            status=self.flight.status,
            connection=self.link.name if self.link else "",
            last_rx=self.last_rx,
            stopped=self.stopped,
            generation=self.session,
            recording_error=self.recorder.error,
            writing=self.recorder.recording and not self.stopped,
            target=self.target,
            joystick=self.axes,
            forwarding=self.forward,
            forward_epoch=self.forward_epoch,
            ports=self.ports,
            messages=self._history[0],
            responses=self._history[1],
            transfer=self.transfer,
            pressure_count=self.profile_index,
            profile_info=f"{self.profile_name} · {len(self.profile)} samples",
            pressure_reference=self.reference,
            pressure_locked=self.awaiting_pressure or self.profile_index is not None,
            rejected=self.rejected,
        )

    def _save(self, func, *args, **kwargs):
        try:
            func(*args, **kwargs)
        except (OSError, ValueError) as exc:
            error = str(exc)
            if error != self.recorder.error:
                self.note("Recording failed: " + error, error=True, persist=False)
            self.recorder.error = error

    def stop_profile(self):
        self.awaiting_pressure = False
        self.profile_index = None
        self.next_pressure = None

    def stop_forwarding(self):
        """Invalidate any open review, including a rapid unplug/replug between UI ticks."""
        self.forward = False
        self.forward_epoch += 1
        self._sent_axes = [None] * 3

    def _next_session(self, *, new_file=True):
        self.session += 1
        self.stop_forwarding()
        self.last_rx = self.target = None
        self.flight = Flight(self.cfg.capacity)
        self.rejected = 0
        self.stopped = False
        if new_file:
            self._save(self.recorder.close)
            self.recorder = Journal(self.cfg.output)

    def refresh(self):
        try:
            self.ports = (SIM,) + tuple(self.find_ports())
            self.note(f"{len(self.ports) - 1} serial port(s) available")
        except (OSError, ImportError) as exc:
            self.ports = (SIM,)
            self.note(f"Port scan failed: {exc}", error=True)

    def connect(self, name):
        if self.link:
            raise ValueError("Disconnect the current source first")
        if name not in dict(self.ports):
            raise ValueError("Refresh and select an available port")
        peer = (
            Simulator(self.cfg.team, self.reference)
            if name == "SIM"
            else self.open_radio(name, self.cfg.baud)
        )
        self.link = peer
        self._next_session()
        self._save(self.recorder.probe)
        self.note(f"Connected to {name} · team {self.cfg.team}")

    def disconnect(self):
        old = self.link
        self.session += 1
        self.stop_profile()
        self.stop_forwarding()
        if self.transfer is not None:
            self.note("Log transfer interrupted", error=True)
        self.transfer = None
        if old:
            try:
                old.close()
            except OSError as exc:
                self.note(f"Close failed: {exc}", error=True)
            self.note("Disconnected")
        self.link = None
        self._save(self.recorder.close)

    def send(self, action, args=(), *, selected=True, joystick=False):
        if not self.link:
            raise ValueError("Connect to a source first")
        if self.transfer is not None:
            raise ValueError("Log transfer in progress")
        ids = self.cfg.ids_for(action, selected=selected, joystick=joystick)
        text = encode(self.cfg.team, action, args, ids=ids)
        self.link.write(text, self.clock())
        self.note("TX  " + text)

    def dispatch(self, request):
        """Check again on the device side: the UI may be showing a previous session."""
        action, args = request.action, request.args
        try:
            if request.generation != self.session:
                raise ValueError("Session changed · request discarded")
            if self.transfer is not None and action != "disconnect":
                raise ValueError("Wait for log transfer or disconnect")
            if action == "refresh":
                self.refresh()
            elif action == "connect":
                self.connect(args[0])
            elif action == "disconnect":
                self.disconnect()
            elif action == "reset_data":
                self.events.clear()
                self.replies.clear()
                self.stop_profile()
                self._next_session()
                self.note("New session · previous files retained")
            elif action == "load_profile":
                try:
                    self.select_profile(*args)
                except OSError as exc:
                    # Local input failures do not indicate a serial link failure.
                    raise ValueError(f"Cannot open pressure file: {exc}") from exc
            elif action == "tuning":
                sensitivity = float(args[0])
                if not 0 <= sensitivity <= 1:
                    raise ValueError("Sensitivity must be between 0 and 1")
                self.interval = integer(args[1], 1, 2000, "Interval in ms") / 1000
                self.sensitivity = sensitivity
                self.note(f"Joystick · Δ {sensitivity:g} · {args[1]} ms")
            elif action == "end_forward":
                # A second stop request must never start forwarding again.
                self.stop_forwarding()
                self.note("Joystick forwarding disabled")
            elif action == "forward":
                if (
                    self.stopped
                    or self.axes is None
                    or not self.link
                    or self.flight.status.control != "MANUAL"
                ):
                    raise ValueError("Connect a joystick and select manual mode first")
                if args != (self.forward_epoch,):
                    raise ValueError("Joystick session changed · review forwarding again")
                self.forward = True
                self.forward_epoch += 1
                self._sent_axes = [None] * 3
                self.note("Joystick forwarding enabled")
            else:
                if action == "mode" and args[0] == "ACTIVATE" and not self.profile:
                    raise ValueError("No pressure profile loaded")
                if action == "control" and args[0] == "MANUAL" and self.axes is None:
                    raise ValueError("Manual mode needs a connected joystick")
                if action == "start" and isinstance(self.link, Simulator) and not self.link.ready:
                    raise ValueError("Calibrate the simulated altimeter first")
                self.send(action, args, selected=request.selected)
                if action == "gps":
                    self.target = coordinates(*args)
                elif action == "start":
                    calibration = self.flight.status.calibration
                    self._next_session(new_file=self.stopped or self.flight.count > 0)
                    self.flight.status = replace(self.flight.status, calibration=calibration)
                elif action == "stop":
                    self.session += 1
                    self.stop_profile()
                    self.stopped = True
                    self.stop_forwarding()
                    self._save(self.recorder.close, keep_activity=True)
                    self.note("Session closed" if not self.recorder.error else "Check recording error")
                elif action == "reset_processor":
                    self.stop_profile()
                    self._next_session()
                elif action == "mode" and args[0] == "ACTIVATE":
                    self.awaiting_pressure = True
                elif action == "mode" and args[0] in ("ENABLE", "DISABLE"):
                    self.stop_profile()
                elif action == "control" and args[0] == "AUTONOMOUS":
                    self.stop_forwarding()
                elif action == "altimeter":
                    self.flight.status = replace(self.flight.status, calibration="Requested")
            return True
        except (ValueError, IndexError, OSError, ImportError) as exc:
            self.note(str(exc), error=True)
            if isinstance(exc, OSError) and self.link:
                self.disconnect()
            return False

    def _reject(self, reason, raw):
        self.rejected += 1
        if not self.stopped:
            self._save(self.recorder.problem, "Rejected", reason, raw)
        self.note(f"Rejected row: {reason}", error=True)

    def receive(self, line):
        if isinstance(line, BadFrame):
            self._reject(line.reason, line.raw)
            return
        if line is None:
            self._reject("Unreadable or oversized serial line", "")
            return
        text = line.strip()
        if self.transfer is not None or (text.startswith("$") and "$LOGFILE:BEGIN" in text):
            if self.transfer is None:
                self.note("Receiving flight log · commands paused")
                self.transfer = 0
                self.stop_forwarding()
            self._save(self.recorder.line, line)
            self.transfer += 1
            if "$LOGFILE:END" in text:
                self._save(self.recorder.finish)
                message = (
                    "Log transfer finished"
                    if not self.recorder.error
                    else "Log transfer ended with file errors"
                )
                self.note(message, error=bool(self.recorder.error))
                self.transfer = None
            return
        if not text or text.startswith("#"):
            return
        was_manual = self.flight.status.control == "MANUAL"
        if text.startswith("$"):
            self.flight.reply(text)
            self.note(text.partition(":")[2].strip() or text, error=text.startswith("$E"), inbound=True)
            if "SIM_START" in text and not text.startswith("$E") and self.awaiting_pressure:
                self.awaiting_pressure = False
                if self.profile:
                    self.profile_index = 0
                    self.next_pressure = self.clock() + 1
                else:
                    self.note("No pressure data to send", error=True)
            if not self.stopped:
                self._save(self.recorder.response, text)
        else:
            try:
                pkt = decode_line(text, recover=True)
            except (ValueError, OverflowError) as exc:
                self._reject(str(exc), line)
                return
            if self.flight.needs_reset(pkt):
                stopped = self.stopped
                self._next_session()
                self.stop_profile()
                self.stopped = stopped
                self.note("New source or mission time reset")
            if pkt.repaired:
                reason = "Missing " + ", ".join(pkt.repaired)
                if not self.stopped:
                    self._save(self.recorder.problem, "Partial", reason, line)
                self.note(f"Packet #{pkt.serial}: {reason}", error=True)
            self.flight.add(pkt)
            if self.flight.samples[-1].delayed:
                self.note(f"Late packet #{pkt.serial} · recorded in receive order")
            else:
                self.last_rx = self.clock()
            if not self.stopped:
                self._save(self.recorder.packet, pkt, self.flight.count, text)
        if was_manual and self.flight.status.control != "MANUAL":
            self.stop_forwarding()

    def pump(self):
        if not self.link:
            return
        try:
            now = self.clock()
            for text in self.link.read(now):
                self.receive(text)
            if self.transfer is None and self.next_pressure is not None and now >= self.next_pressure:
                index = min(self.profile_index, len(self.profile) - 1)
                self.send("pressure", (self.profile[index],))
                self.profile_index = index + 1
                self.next_pressure = now + 1
        except (OSError, ValueError) as exc:
            self.note(f"Link lost: {exc}", error=True)
            self.disconnect()

    def joystick(self, axes, buttons):
        if axes is None:
            if self.axes is not None:
                self.note("Joystick disconnected")
                self.stop_forwarding()
            self.axes = None
            return
        if self.axes is None:
            self.note("Joystick connected")
        self.axes = clean_axes(axes)
        if not (
            self.forward
            and self.link
            and self.flight.status.control == "MANUAL"
            and self.transfer is None
            and not self.stopped
        ):
            return
        for i, axis in enumerate(self.axes):
            before = self._sent_axes[i]
            if before is None or abs(axis - before) > self.sensitivity or (axis == 0 and before):
                self.send("axis", (("ROL", "PIT", "YAW")[i], axis))
                self._sent_axes[i] = axis
        for index in buttons:
            self.send("release", (index,), joystick=True)


class Worker:
    """No device reads, sleeps or filesystem flushes in page callbacks."""

    def __init__(self, cfg, *, simulate=False, joystick=True, warning=""):
        self.station = Station(cfg)
        self.simulate = simulate
        self.joystick_enabled = joystick
        self.warning = warning
        self.jobs = queue.SimpleQueue()
        self.stop = threading.Event()
        self.current = self.station.snapshot()
        self.thread = threading.Thread(target=self._run, name="station", daemon=True)

    def submit(self, request):
        self.jobs.put(request)

    def snapshot(self):
        return self.current

    def _run(self):
        base = self.station
        stick = None
        next_poll = 0
        try:
            base.refresh()
            base._save(base.recorder.probe)
            if self.warning:
                base.note(self.warning, error=True)
            if self.simulate:
                base.connect("SIM")
                for command in ("altimeter", "start"):
                    base.dispatch(Request(base.session, command))
                    base.pump()
            if self.joystick_enabled:
                try:
                    stick = Stick()
                except Exception as exc:  # noqa: BLE001 - optional SDL backends can raise driver-specific errors
                    base.note(f"Joystick unavailable: {exc}", error=True)
            while not self.stop.is_set():
                base.pump()
                for _ in range(32):
                    try:
                        job = self.jobs.get_nowait()
                    except queue.Empty:
                        break
                    base.dispatch(job)
                if stick and time.monotonic() >= next_poll:
                    next_poll = time.monotonic() + base.interval
                    try:
                        base.joystick(*stick.sample())
                    except OSError as exc:
                        base.note(f"Joystick transmission failed: {exc}", error=True)
                        base.disconnect()
                    except Exception as exc:  # noqa: BLE001 - isolate controller events from acquisition
                        base.note(f"Joystick stopped: {exc}", error=True)
                        base.joystick(None, ())
                        stick.close()
                        stick = None
                self.current = base.snapshot()
                self.stop.wait(min(0.01, base.interval))
        except Exception as exc:
            base.note(f"Acquisition stopped: {exc}", error=True)
            base.recorder.error = str(exc)
            raise
        finally:
            base.disconnect()
            self.current = base.snapshot()
            if stick:
                stick.close()

    def close(self):
        self.stop.set()
        if self.thread.is_alive():
            self.thread.join(timeout=4)
