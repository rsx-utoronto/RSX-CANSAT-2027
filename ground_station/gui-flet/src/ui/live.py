"""Live, replay and orientation pages share one responsive presentation."""

import time

import flet as ft

from flight.demo import CENTER
from flight.geo import Viewport
from flight.model import CONTAINER_PHASES, PHASES
from flight.telemetry import ANGULAR, GYRO, QUAT, VELOCITY, XYZ

from .common import BOLD, Header, box, button, call, label, row, value_text
from .mapping import MapPane
from .orientation import Aircraft, Instruments
from .plots import Navigation, Plot, chart_data
from .review import Review


class Dashboard:
    def __init__(
        self,
        page,
        source,
        appearance,
        tiles=None,
        *,
        flight_only=False,
        replay=False,
        origin=CENTER,
        zoom=15,
        horizon=50,
        stale=3,
        analysis=None,
    ):
        self.page, self.source, self.look = page, source, appearance
        self.root = ft.Column(spacing=0, expand=True)
        self.origin, self.zoom, self.threshold = origin, zoom, stale
        self.tiles = tiles
        self.nav = Navigation(horizon)
        self.map = Viewport(origin, zoom)
        self.state = source.snapshot()
        self.flight_only = flight_only
        self.player = Review(self, source) if replay else None
        self.analysis = analysis
        self.saver = self.player.csv_picker if self.player else ft.FilePicker()
        if not self.player:
            page.services.append(self.saver)
        self.focus = "attitude" if flight_only else None
        self.compact_index = 0
        self.geometry = None
        self.compact = False
        self.key = None

    @property
    def p(self):
        return self.look.colors

    @property
    def data(self):
        return self.state.flight

    @property
    def vector_time(self):
        pkt = self.data.latest
        elapsed = 0
        if not self.state.replay and self.state.last_rx is not None:
            elapsed = max(0, time.monotonic() - self.state.last_rx)
        return (pkt.timeline if pkt else 0) + elapsed

    def expand(self, index):
        self.focus = None if self.focus == index else index
        self.rebuild()

    def choose(self, index):
        self.compact_index = index
        self.focus = None
        self.rebuild()

    def show_new_flight(self):
        self.map = Viewport(self.origin, self.zoom)
        self.nav.reset()
        self.focus = None
        self.rebuild()

    def rebuild(self):
        self.geometry = None
        self.refresh(True)

    def navigate(self, method, factor=None):
        index = self.compact_index if self.compact and self.focus is None else self.focus
        data = chart_data(self.data, index, self.nav.freeze)
        if method == "follow":
            self.nav.reset()
        elif method == "zoom":
            self.nav.zoom(data, factor, index)
        elif method == "pan":
            self.nav.pan(data, factor, index)
        self.paint()

    def _instrument(self, index, w, h):
        if index == "map":
            panel = MapPane(self, w, h, self.focus == index)
        elif index == "attitude":
            panel = Aircraft(self, w, h)
        elif index == "horizon":
            panel = Instruments(self, w, h)
        elif index == "details":
            self.details = ft.ListView(expand=True, spacing=5, padding=12)
            return box(self.p, self.details, w, h)
        else:
            panel = Plot(self, index, w, h, self.focus == index)
        self.instruments.append(panel)
        return panel.control

    def _grid(self, width, height, margin):
        gap = margin
        top_h = int((height - gap) * 0.601)
        low_h = height - gap - top_h
        mid_w = int((width - 2 * gap) * 0.32)
        side = max(239, int((width - 2 * gap) * 0.19))
        main = width - mid_w - side - 2 * gap
        size, extra = divmod(width - 3 * gap, 4)
        first = row(
            [self._instrument(k, w, top_h) for k, w in [(0, main), ("map", mid_w), ("horizon", side)]],
            gap=gap,
        )
        last = row([self._instrument(i + 1, size + (i < extra), low_h) for i in range(4)], gap=gap)
        return ft.Column([first, last], spacing=gap)

    def _navigation(self, width):
        p = self.p
        controls = []
        if self.focus is not None:
            controls.append(
                button(
                    p,
                    "Back" if self.compact else "All plots",
                    call(self.expand, self.focus),
                    icon=ft.Icons.ARROW_BACK,
                    kind="tint",
                )
            )
        if self.compact and self.focus is None:
            choices = [
                (0, "Altitude"),
                ("map", "GPS"),
                (1, "Battery"),
                (2, "Accel"),
                (3, "Gyro"),
                (4, "Angular"),
                ("horizon", "Horizon"),
                ("attitude", "Attitude"),
                ("details", "Details"),
            ]
            for k, title in choices:
                controls.append(
                    button(
                        p, title, call(self.choose, k), kind="tint" if k == self.compact_index else "plain"
                    )
                )
        else:
            self.phases = ft.Row(spacing=8)
            if width >= 960:
                controls.append(self.phases)
        self.pin = label("", 14, p.amber, BOLD)
        controls.extend(
            [
                self.pin,
                button(
                    p,
                    "",
                    call(self.navigate, "pan", -0.42),
                    icon=ft.Icons.CHEVRON_LEFT,
                    width=48,
                    tip="Earlier",
                ),
                button(
                    p,
                    "",
                    call(self.navigate, "zoom", 2),
                    icon=ft.Icons.REMOVE,
                    width=48,
                    tip="Longer time window",
                ),
                button(
                    p,
                    "",
                    call(self.navigate, "zoom", 0.5),
                    icon=ft.Icons.ADD,
                    width=48,
                    tip="Shorter time window",
                ),
                button(
                    p,
                    "",
                    call(self.navigate, "pan", 0.42),
                    icon=ft.Icons.CHEVRON_RIGHT,
                    width=48,
                    tip="Later",
                ),
                button(p, "Follow", call(self.navigate, "follow"), icon=ft.Icons.PLAY_ARROW, kind="tint"),
            ]
        )
        if not self.compact and self.focus != "details":
            controls.append(
                button(p, "More telemetry", call(self.expand, "details"), icon=ft.Icons.MORE_HORIZ)
            )
        return box(
            p,
            row(controls, gap=6, scroll=ft.ScrollMode.AUTO, alignment=ft.MainAxisAlignment.SPACE_BETWEEN),
            width,
            58,
            ft.Padding.symmetric(horizontal=6, vertical=5),
        )

    def _layout(self, width, height):
        self.look.style(self.page)
        name = "Orientation" if self.flight_only else ("Flight replay" if self.player else "Live data")
        self.header = Header(self.page, self.look, name, width, self.rebuild)
        self.instruments = []
        self.details = self.phases = self.pin = self.active_phase = None
        self.metrics = []
        self.root.controls = [self.header.control]
        margin = 14 if width >= 1250 else 9
        inner = max(296, width - 2 * margin)
        body_h = height - self.header.height - 2 * margin
        if self.player:
            footer = self.player.build(width)
            body_h -= self.player.height
        if not self.flight_only:
            body_h -= 58 + margin
        self.compact = width < 1110 or body_h < 522
        show_metrics = self.look.summary and not self.flight_only and self.focus is None and body_h >= 392
        if show_metrics:
            body_h -= 50 + margin
        body_h = max(320, body_h)
        items = []
        if show_metrics:
            items.append(self._summary(inner))
        if not self.flight_only:
            navigation = self._navigation(inner)
            if self.compact:
                items.append(navigation)
        if self.focus is not None or self.compact:
            panel = self._instrument(
                self.compact_index if self.focus is None else self.focus, inner, body_h
            )
        else:
            panel = self._grid(inner, body_h, margin)
        items.append(panel)
        if not self.compact and not self.flight_only:
            items.append(navigation)
        self.root.controls.append(
            ft.Container(
                ft.Column(items, spacing=margin, scroll=ft.ScrollMode.AUTO), expand=True, padding=margin
            )
        )
        if self.player:
            self.root.controls.append(footer)

    def _summary(self, width):
        p = self.p
        names = (
            "GPS altitude",
            "GPS time",
            "Command echo",
            "Altimeter",
            "Stick  ·  R / P / Y",
            "Input quality",
        )
        cells = []
        narrow = width < 1060
        for i, title in enumerate(names):
            if i:
                cells.append(ft.VerticalDivider(width=1, color=p.line, leading_indent=6, trailing_indent=6))
            value = label("—", 16, p.text, BOLD)
            self.metrics.append(value)
            content = ft.Column(
                [label(title, 12, p.quiet), value], spacing=1, alignment=ft.MainAxisAlignment.CENTER
            )
            cells.append(
                ft.Container(
                    content,
                    padding=ft.Padding.symmetric(horizontal=14),
                    width=220 if narrow and i in (2, 4, 5) else 150 if narrow else None,
                    expand=None if narrow else (4 if i in (2, 4, 5) else 3),
                )
            )
        return box(p, row(cells, gap=0, scroll=ft.ScrollMode.AUTO if narrow else None), width, 50)

    def _readings(self):
        if not self.metrics:
            return
        pkt = self.data.latest
        state = self.state
        readings = pkt.fields if pkt else {}
        quality = [
            f"{v} {name}"
            for name, v in (
                ("partial", self.data.partial),
                ("late", self.data.delayed),
                ("rejected", state.rejected),
            )
            if v
        ]
        values = (
            value_text(pkt.values["GPS_ALTITUDE"]) + " m" if pkt else "—",
            readings.get("GPS_TIME") or "—",
            readings.get("CMD_ECHO") or "—",
            ("SIM: sea level" if state.pressure_reference == "sea_level" else "SIM: first pressure")
            if state.connection == "SIM" and state.status.mode == "S"
            else state.status.calibration,
            "  /  ".join(f"{a:+.2f}" for a in state.joystick) if state.joystick else "Not connected",
            " · ".join(quality) or ("Clean" if pkt else "Waiting"),
        )
        for control, value in zip(self.metrics, values):
            control.value = control.tooltip = value
        self.metrics[-1].color = self.p.amber if quality else self.p.accent

    def _phase_labels(self, full):
        pkt = self.data.latest
        flow = CONTAINER_PHASES if pkt and pkt.container else PHASES
        current = self.state.status.phase
        reached = [name for _, name in self.data.changes]
        furthest = max((flow.index(name) for name in [*reached, current] if name in flow), default=-1)
        if full or current not in flow:
            phases = flow if full else flow[:3]
        else:
            previous = next((name for name in reversed(reached) if name != current), None)
            upcoming = [name for name in flow[furthest + 1 :] if name not in reached]
            phases = ([previous] if previous else []) + [current] + upcoming[: 1 if previous else 2]
        for phase in phases:
            active = phase == current
            skipped = not active and phase not in reached and phase in flow and flow.index(phase) < furthest
            kind, role, color = (
                ("Current", "current_state", self.p.accent)
                if active
                else ("Skipped", "skipped_state", self.p.danger)
                if skipped
                else ("Previous", "previous_state", self.p.text)
                if phase in reached
                else ("Upcoming", "next_state", self.p.quiet)
            )
            text = phase.replace("_", " ").title()
            color = self.p.role("status", role, color)
            item = label(f"{text} · {kind}" if full else text, 15, color, BOLD if active else None)
            if active and not full:
                self.active_phase = item
            yield item

    def _information(self):
        p, state = self.p, self.state
        pkt = self.data.latest
        status = state.status
        items = [
            label("Flight phases", 20, p.text, BOLD),
            ft.Row(list(self._phase_labels(True)), wrap=True, run_spacing=8, spacing=18),
            ft.Divider(color=p.line),
        ]
        measurements = [
            ("Source", state.connection or "Disconnected"),
            ("Port", "Read only" if state.replay else "Open" if state.connection else "Closed"),
            (
                "Session",
                "Browser / local replay"
                if state.replay
                else ("Recording" if state.writing else "Not recording"),
            ),
            ("Altitude calibration", status.calibration),
            ("Telemetry mode", {"F": "Flight", "S": "Simulation"}.get(status.mode, "Unknown")),
            ("Flight control", status.control or "Unknown"),
            (
                "Joystick R / P / Y",
                "  /  ".join(f"{a:.2f}" for a in state.joystick) if state.joystick else "Not connected",
            ),
            ("Rejected lines", str(state.rejected)),
            ("Partial / late rows", f"{self.data.partial} / {self.data.delayed}"),
            (
                "Phase history",
                "  /  ".join(f"{stamp:g}s {phase.replace('_', ' ')}" for stamp, phase in self.data.changes)
                or "—",
            ),
            (
                "Camera 1 / 2",
                "  /  ".join({None: "Unknown", True: "On", False: "Off"}[v] for v in status.cameras),
            ),
        ]
        if self.player and self.source.report.first_issue:
            measurements.insert(
                0, ("Import notes", self.source.report.summary() + " · " + self.source.report.first_issue)
            )
        if state.recording_error:
            measurements.insert(0, ("File error", state.recording_error))
        if state.target:
            lat, lon, radius = state.target
            measurements.append(("GPS target", f"{lat:.7f}, {lon:.7f}   /   {radius:g} m"))
        if pkt:
            measurements += [
                ("Identity", pkt.identity),
                ("Mission time", pkt.fields["MISSION_TIME"]),
                ("Packets received / sent", f"{self.data.count} / {pkt.serial}"),
                ("Command echo", pkt.fields["CMD_ECHO"] or "—"),
                ("GPS time", pkt.fields.get("GPS_TIME", "—")),
                ("Satellite count", pkt.fields.get("GPS_SATS", "—")),
                ("GPS coordinates", f"{pkt.gps[0]:.7f}, {pkt.gps[1]:.7f}" if pkt.gps else "—"),
                ("GPS altitude", value_text(pkt.values["GPS_ALTITUDE"]) + " m"),
                ("Temperature", value_text(pkt.values["TEMPERATURE"]) + " °C"),
                ("Pressure", value_text(pkt.values["PRESSURE"], 0) + " Pa"),
                ("Altitude", value_text(pkt.values["ALTITUDE"], 2) + " m"),
                (
                    "Voltage / current",
                    value_text(pkt.values["VOLTAGE"], 3)
                    + " V   /   "
                    + value_text(pkt.values["CURRENT"], 1)
                    + " mA",
                ),
            ]
            if not pkt.container:
                for title, keys, units in (
                    ("Acceleration X / Y / Z", XYZ, "m/s²"),
                    ("Angular rate R / P / Y", GYRO, "°/s"),
                    ("Angular acceleration R / P / Y", ANGULAR, "°/s²"),
                    ("Velocity X / Y / Z", VELOCITY, "m/s"),
                    ("Quaternion W / X / Y / Z", QUAT, ""),
                ):
                    measurements.append(
                        (title, "   /   ".join(pkt.fields.get(k) or "—" for k in keys) + " " + units)
                    )
            if pkt.container:
                measurements += [
                    ("Command count", pkt.fields["COMMAND_COUNT"]),
                    ("Mechanism state", pkt.fields["MECH_STATE"]),
                ]
        for k, v in measurements:
            items.append(
                ft.Container(
                    row(
                        [
                            label(k, 15, p.quiet, expand=1, max_lines=2),
                            ft.Text(v, size=16, color=p.text, weight=BOLD, selectable=True, expand=2),
                        ]
                    ),
                    padding=ft.Padding.symmetric(horizontal=14, vertical=10),
                    bgcolor=p.raised,
                    border_radius=8,
                )
            )
        self.details.controls = items

    def paint(self):
        self._readings()
        if self.pin is not None:
            selected = self.nav.selection
            self.pin.value = (
                f"#{selected.serial}  ·  {selected.timeline:.3f} s"
                if selected
                else ("Inspecting" if self.nav.anchor is not None else "")
            )
            self.pin.visible = bool(self.pin.value)
        if self.phases is not None:
            labels = list(self._phase_labels(False))
            self.phases.controls = []
            for i, phase in enumerate(labels):
                if i:
                    self.phases.controls.append(
                        ft.Icon(ft.Icons.CHEVRON_RIGHT, size=16, color=self.p.quiet)
                    )
                self.phases.controls.append(phase)
        for item in self.instruments:
            item.render()
        if self.details:
            self._information()

    def refresh(self, force=False):
        state = self.source.snapshot()
        w, h = int(self.page.width or 1200), int(self.page.height or 780)
        if self.state.generation != state.generation:
            self.nav.reset()
            self.map = Viewport(self.origin, self.zoom)
            self.geometry = None
        fresh_target = (self.key is None or self.state.target != state.target) and state.target is not None
        axes_changed = self.state.joystick != state.joystick
        self.state = state
        if (
            self.nav.selection
            and state.flight.packets
            and self.nav.selection.timeline < state.flight.packets[0].timeline
            and self.nav.selection not in state.flight.approach
        ):
            self.nav.anchor = self.nav.selection = None
        geometry = (w, h, self.look.name, self.look.summary)
        if self.geometry != geometry:
            self.geometry = geometry
            self._layout(w, h)
            force = True
        if fresh_target:
            visible = next((item for item in self.instruments if isinstance(item, MapPane)), None)
            self.map.fit_circle(
                state.target,
                visible.w if visible else 400,
                visible.h if visible else 300,
                until=self.data.fixes,
            )
        self.header.show(state, self.threshold)
        if self.player:
            self.player.update()
        key = (
            id(state.flight),
            state.status,
            state.target,
            state.connection,
            state.forwarding,
            state.recording_error,
            state.rejected,
            state.writing,
        )
        if force or key != self.key:
            self.key = key
            self.paint()
        else:
            for item in self.instruments:
                if axes_changed and isinstance(item, Instruments):
                    item.render()
                if isinstance(item, Aircraft) and item.aging():
                    item.render()
            if axes_changed:
                self._readings()
                if self.details:
                    self._information()
        if self.active_phase is not None:
            pulse = self.look.pulse and not state.stopped and (not self.player or self.source.running)
            self.active_phase.opacity = 0.60 if pulse and int(time.monotonic() / 0.9) % 2 else 1
