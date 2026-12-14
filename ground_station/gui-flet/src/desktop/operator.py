"""Touch-first Command Center. A click submits an intent, never writes a serial port."""

import flet as ft

from ui.common import BOLD, Header, box, button, call, input_border, input_colors, label, number_pad, row

from .wire import RELEASES, SENSORS, SERVOS, Request, encode

SECTIONS = (
    ("Connection", ft.Icons.CABLE),
    ("Mission", ft.Icons.FLIGHT_TAKEOFF),
    ("Setup", ft.Icons.TUNE),
    ("Calibration", ft.Icons.STRAIGHTEN),
    ("Devices", ft.Icons.SETTINGS_INPUT_COMPONENT),
    ("Advanced", ft.Icons.TERMINAL),
)

REVIEWS = {
    "stop": "Stop telemetry and close the current CSV?",
    "log": "Retrieve the flight log? Controls pause until transfer ends or you disconnect.",
    "dc": "Send the DC input to the selected device?",
    "servo": "Move the selected servo?",
    "release": "Activate the selected mechanism?",
    "reset_processor": "Restart the payload processor?",
    "reset_data": "Clear the displayed data and logs? Previous recordings are retained.",
    "custom": "Send this custom message exactly as shown?",
    "disconnect": "Disconnect this source and close its recording?",
    "control": "Change the flight control mode?",
    "forward": "Forward joystick movements and mapped device buttons in manual mode?",
}


class LogPane:
    PAGE = 120

    def __init__(self, owner, satellite, w, h):
        p = owner.p
        self.owner = owner
        self.satellite = satellite
        self.hold = satellite in owner.held
        self.shown = ()
        self.pause = button(p, "Held" if self.hold else "Hold", call(self.toggle))
        follow = button(p, "Latest", call(self.resume), kind="tint")
        name = "Payload log" if satellite else "Station log"
        title = label(name, 18, p.text, BOLD, expand=True)
        self.body = ft.ListView(expand=True, auto_scroll=not self.hold, spacing=8)
        header = row([title, self.pause, follow], gap=6)
        self.earlier = button(
            p, "", call(self.browse, -1), icon=ft.Icons.CHEVRON_LEFT, width=48, tip="Older entries"
        )
        self.later = button(
            p, "", call(self.browse, 1), icon=ft.Icons.CHEVRON_RIGHT, width=48, tip="Newer entries"
        )
        self.range = label("", 14, p.quiet, expand=True, text_align=ft.TextAlign.CENTER)
        self.pages = row([self.earlier, self.range, self.later], visible=False)
        self.control = box(
            p,
            ft.Column([header, ft.Divider(height=1, color=p.line), self.body, self.pages], spacing=8),
            w,
            h,
            14,
        )

        self.control.bgcolor = p.role("logs", "background", p.card)

    @property
    def history(self):
        return self.owner.state.responses if self.satellite else self.owner.state.messages

    def browse(self, by):
        if not self.hold:
            self.toggle()
        records, end = self.owner.held[self.satellite]
        # Page backwards from the newest row so the first, partial page
        # doesn't steal entries from the next one.
        first_end = len(records) % self.PAGE or self.PAGE
        end = min(len(records), max(first_end, end + by * self.PAGE))
        self.owner.held[self.satellite] = records, end
        self.render()
        if self.body.parent:
            self.owner.page.run_task(self.body.scroll_to, 0)

    def toggle(self):
        if self.hold:
            self.resume()
        else:
            self.hold = True
            self.owner.held[self.satellite] = self.history, len(self.history)
            self.pause.content = "Held"
            self.body.auto_scroll = False

    def resume(self):
        self.hold = False
        self.owner.held.pop(self.satellite, None)
        self.pause.content = "Hold"
        self.body.auto_scroll = True
        self.render()
        if self.body.controls and self.body.parent:

            async def end():
                if self.body.parent:
                    await self.body.scroll_to(offset=-1)

            self.owner.page.run_task(end)

    def render(self):
        p = self.owner.p
        records, end = self.owner.held.get(self.satellite, (self.history, len(self.history)))
        start = max(0, end - self.PAGE)
        entries = records[start:end]
        self.pages.visible = len(records) > self.PAGE
        self.earlier.disabled = start == 0
        self.later.disabled = end == len(records)
        self.range.value = f"{start + 1}–{end}  /  {len(records)}"
        if entries == self.shown:
            return
        common = 0
        for old, new in zip(self.shown, entries):
            if old != new:
                break
            common += 1
        del self.body.controls[common:]
        for entry in entries[common:]:
            role = ("sat_" if self.satellite else "gui_") + ("error" if entry.error else "normal")
            default = p.danger if entry.error else (p.accent if entry.text.startswith("TX  ") else p.text)
            color = p.role("logs", role, default)
            text = f"{entry.text}   ×{entry.repeats}" if entry.repeats > 1 else entry.text
            self.body.controls.append(
                ft.Row(
                    [
                        label(entry.time, 13, p.quiet, width=91),
                        ft.Text(text, size=15, color=color, selectable=True, expand=True),
                    ],
                    spacing=6,
                    vertical_alignment=ft.CrossAxisAlignment.START,
                )
            )
        self.shown = entries


class Operator:
    player = None

    def __init__(self, page, source, appearance, cfg, *, restart_live=None):
        self.page, self.source, self.look, self.cfg = page, source, appearance, cfg
        self.restart_live = restart_live
        self.state = source.snapshot()
        self.root = ft.Column(spacing=0, expand=True)
        self.section = 0
        self.geometry = None
        self.tab = 0
        self.edit = {
            "port": "SIM",
            "time": "UTC",
            "mode": "ENABLE",
            "control": "AUTONOMOUS",
            "servo": "0",
            "camera": "1",
            "device": "0",
            "lat": "",
            "lon": "",
            "radius": "",
            "angle": "",
            "motor": "",
            "delta": "0.05",
            "period": "20",
            "custom": "",
        }
        self.panes = []
        self.held = {}
        self.selected_ids = set()
        self.profile_picker = ft.FilePicker()
        page.services.append(self.profile_picker)
        self.form_key = None
        self.confirmation = None

    @property
    def p(self):
        return self.look.colors

    def rebuild(self):
        self.geometry = None
        self.refresh(True)

    def switch(self, index):
        self.section = index
        if self.geometry and self.geometry[0] < 880:
            self.tab = 0
        self.rebuild()

    def show_tab(self, tab):
        self.tab = tab
        self.rebuild()

    def alert(self, message):
        self.page.show_dialog(
            ft.AlertDialog(
                title=ft.Text("Check input"),
                content=ft.Text(message),
                actions=[button(self.p, "OK", call(self.page.pop_dialog))],
            )
        )

    async def restart_view(self, e):
        if self.restart_live:
            await self.restart_live()

    def profiles(self):
        state, p = self.state, self.p
        if state.pressure_locked:
            self.alert("Disable pressure streaming before changing the profile.")
            return

        def choose(name, reference=None):
            self.page.pop_dialog()
            self.submit("load_profile", (name, reference or state.pressure_reference))

        async def pick(e):
            self.page.pop_dialog()
            try:
                files = await self.profile_picker.pick_files(
                    file_type=ft.FilePickerFileType.CUSTOM, allowed_extensions=["txt", "csv"]
                )
                if files and files[0].path:
                    self.source.submit(
                        Request(state.generation, "load_profile", (files[0].path, state.pressure_reference))
                    )
            except (OSError, RuntimeError) as exc:
                self.alert(str(exc))

        dialog = ft.AlertDialog(
            title=label("Pressure rehearsal", 22, p.text, BOLD),
            bgcolor=p.card,
            scrollable=True,
            content=ft.Column(
                [
                    ft.Text(state.profile_info, color=p.text),
                    row(
                        [
                            button(p, "Demo · 56 s", call(choose, "demo"), expand=True),
                            button(p, "Rehearsal · 156 s", call(choose, "rehearsal"), expand=True),
                        ]
                    ),
                    button(p, "Open SIMP file…", pick, kind="tint", icon=ft.Icons.FOLDER_OPEN),
                    ft.Text("Altitude reference · built-in SIM only", color=p.quiet),
                    row(
                        [
                            button(
                                p,
                                title,
                                call(choose, "current", mode),
                                expand=True,
                                kind="accent" if state.pressure_reference == mode else "normal",
                            )
                            for mode, title in (("launch", "First pressure"), ("sea_level", "Sea level"))
                        ]
                    ),
                    ft.Text(
                        "Sea level uses 101325 Pa. Changing the reference does not alter the pressure values sent.",
                        color=p.quiet,
                    ),
                ],
                width=405,
                tight=True,
                horizontal_alignment=ft.CrossAxisAlignment.STRETCH,
            ),
            actions=[button(p, "Close", call(self.page.pop_dialog))],
        )
        self.page.show_dialog(dialog)
        return dialog

    def request(self, action, *fields):
        args = tuple(self.edit[k] for k in fields)
        self.submit(action, args)

    def submit(self, action, args=()):
        if action == "forward":
            args = (self.state.forward_epoch,)
        selected = (
            action not in ("camera", "release")
            or ("camera" if action == "camera" else "device") in self.selected_ids
        )
        ticket = Request(self.state.generation, action, args, selected=selected)
        local = action in (
            "forward",
            "end_forward",
            "reset_data",
            "disconnect",
            "connect",
            "refresh",
            "tuning",
            "load_profile",
        )
        try:
            ids = self.cfg.ids_for(action, selected=selected)
            wire = "" if local else encode(self.cfg.team, action, args, ids=ids)
        except (ValueError, IndexError) as exc:
            self.alert(str(exc))
            return
        if action not in REVIEWS:
            self.source.submit(ticket)
            return
        if self.confirmation is not None:
            return
        self.confirmation = ticket

        def answer(confirmed):
            if self.confirmation is not ticket:
                return
            self.page.pop_dialog()
            self.confirmation = None
            if confirmed:
                self.source.submit(ticket)

        prompt = REVIEWS[action]
        if action == "release":
            prompt = f"Activate {RELEASES[int(args[0])].lower()}?"
        destination = self.state.connection or "Local station"

        async def dismissed(e):
            if self.confirmation is ticket:
                self.confirmation = None

        dialog = ft.AlertDialog(
            title=label("Review action", 22, self.p.text, BOLD),
            modal=True,
            bgcolor=self.p.card,
            on_dismiss=dismissed,
            scrollable=True,
            content=ft.Column(
                [
                    ft.Text(prompt, size=18, color=self.p.text),
                    ft.Text(f"{destination}  ·  Team {self.cfg.team}", color=self.p.quiet, size=16),
                    ft.Text(wire, selectable=True, size=16, visible=bool(wire), color=self.p.amber),
                ],
                width=420,
                tight=True,
            ),
            actions=[
                button(self.p, "Cancel", call(answer, False)),
                button(self.p, "Confirm", call(answer, True), kind="danger"),
            ],
        )
        self.page.show_dialog(dialog)
        return dialog

    def keypad(self, key, title, control):
        def apply(value):
            self.edit[key] = value
            control.content = value or title

        return number_pad(self.page, self.p, self.edit[key], title, apply)

    def text_pad(self, control):
        """An optional software keyboard for a Pi running without an OS keyboard."""
        p = self.p
        text = ft.TextField(
            label="Custom message", value=self.edit["custom"], height=54, max_length=256, text_size=17
        )
        letter_rows = []

        def tap(char):
            current = text.value or ""
            if char == "Clear":
                current = ""
            elif char == "Back":
                current = current[:-1]
            elif char == "Case":
                for line in letter_rows:
                    for key in line.controls:
                        key.content = key.content.swapcase()
                        key.on_click = call(tap, key.content)
            else:
                current += " " if char == "Space" else char
            text.value = current[:256]

        def apply():
            self.edit["custom"] = control.value = text.value or ""
            self.page.pop_dialog()

        def line(chars):
            return row([button(p, ch, call(tap, ch), expand=True, size=16) for ch in chars], gap=5)

        for letters in ("QWERTYUIOP", "ASDFGHJKL", "ZXCVBNM"):
            letter_rows.append(line(letters))
        keys = [
            line("1234567890"),
            *letter_rows,
            line(",.:|-_+/=?"),
            line(["Case", "Space", "Back", "Clear"]),
        ]
        panel = ft.Column([text, *keys], spacing=5, tight=True, width=615)
        dialog = ft.AlertDialog(
            bgcolor=p.card,
            scrollable=True,
            inset_padding=10,
            content_padding=14,
            content=ft.Row([panel], scroll=ft.ScrollMode.AUTO, width=615, tight=True),
            actions=[
                button(p, "Cancel", call(self.page.pop_dialog)),
                button(p, "Apply", call(apply), kind="accent"),
            ],
        )
        self.page.show_dialog(dialog)
        return dialog

    def numeric(self, key, title):
        control = button(self.p, self.edit[key] or title, None, expand=True, tip=title)
        control.on_click = call(self.keypad, key, title, control)
        return control

    def select(self, key, title, options):
        async def change(e):
            self.edit[key] = e.control.value
            self.selected_ids.add(key)

        return ft.Dropdown(
            label=title,
            value=self.edit[key],
            expand=True,
            text_size=15,
            height=55,
            options=[ft.DropdownOption(key=str(v), text=name) for v, name in options],
            on_select=change,
            color=self.p.input_text or self.p.text,
            fill_color=self.p.role("inputs", "background", None),
            hover_color=self.p.role("inputs", "focus_background", None),
            border=input_border(self.p),
            content_padding=ft.Padding.symmetric(horizontal=12, vertical=5),
            disabled=key == "port" and bool(self.state.connection),
        )

    def action(self, title, op, *fields, kind="normal", enabled=True, grow=False, icon=None):
        return button(
            self.p,
            title,
            call(self.request, op, *fields),
            expand=grow,
            icon=icon,
            kind=kind,
            disabled=not enabled,
            height=56 if kind == "accent" or op == "stop" else 50,
        )

    def _fields(self):
        s, p = self.state, self.p
        linked = bool(s.connection)
        send = self.action

        def hint(text):
            return label(text, 14, p.quiet, max_lines=3)

        def pair(title, op, key, caption, values):
            return row(
                [self.select(key, caption, [(v, v) for v in values]), send(title, op, key, enabled=linked)]
            )

        if self.section == 0:
            if self.edit["port"] not in dict(s.ports):
                self.edit["port"] = "SIM"
            fields = [
                row(
                    [
                        self.select("port", "Source", s.ports),
                        button(
                            p,
                            "",
                            call(self.request, "refresh"),
                            width=48,
                            icon=ft.Icons.REFRESH,
                            tip="Refresh ports",
                        ),
                    ]
                ),
                hint(
                    f"Team {self.cfg.team}    /    {self.cfg.baud} baud    /    {s.connection or 'Port closed'}"
                ),
                send(
                    "Check connection",
                    "ping",
                    enabled=linked,
                    kind="accent" if linked else "normal",
                    icon=ft.Icons.SENSORS,
                ),
                send("Disconnect", "disconnect", kind="danger")
                if linked
                else send("Open port", "connect", "port", kind="accent", icon=ft.Icons.CABLE),
                hint("For SIM, calibrate altitude or enable a pressure rehearsal before starting."),
            ]
            if self.restart_live:
                fields.append(button(p, "Restart live view", self.restart_view, icon=ft.Icons.OPEN_IN_NEW))
        elif self.section == 1:
            fields = [
                row(
                    [
                        send("Start mission", "start", enabled=linked, grow=True, kind="accent"),
                        send("Stop mission", "stop", enabled=linked, grow=True, kind="danger"),
                    ]
                ),
                send("Retrieve flight log", "log", enabled=linked, icon=ft.Icons.DOWNLOAD),
                hint("Retrieval pauses other commands until the file transfer ends."),
                hint("Recordings · " + str(self.cfg.output)),
            ]
        elif self.section == 2:
            fields = [
                pair("Set time", "time", "time", "Clock", ("UTC", "GPS")),
                row(
                    [
                        self.select(
                            "mode",
                            "SIM · "
                            + ("sea level" if s.pressure_reference == "sea_level" else "first pressure"),
                            [(v, v) for v in ("ENABLE", "ACTIVATE", "DISABLE")],
                        ),
                        button(
                            p,
                            "Profile",
                            call(self.profiles),
                            kind="tint",
                            tip=s.profile_info,
                            disabled=s.pressure_locked,
                        ),
                        send("Set simulation", "mode", "mode", enabled=linked),
                    ],
                    gap=6,
                ),
                pair("Set control", "control", "control", "Flight control", ("AUTONOMOUS", "MANUAL")),
                hint("GPS target · latitude, longitude and radius (m)"),
                row(
                    [
                        self.numeric("lat", "Latitude"),
                        self.numeric("lon", "Longitude"),
                        self.numeric("radius", "Radius"),
                    ],
                    gap=5,
                ),
                send("Set GPS target", "gps", "lat", "lon", "radius", kind="tint", enabled=linked),
            ]
        elif self.section == 3:
            fields = [send("Calibrate altitude", "altimeter", enabled=linked, kind="accent")]
            for names in (
                ("Accelerometer", "Time of flight"),
                ("Magnetometer", "Gyroscope"),
                ("Next step",),
            ):
                fields.append(
                    row(
                        [
                            button(
                                p,
                                name,
                                call(self.submit, "calibrate", (SENSORS[name],)),
                                disabled=not linked,
                                expand=True,
                            )
                            for name in names
                        ]
                    )
                )
            fields.append(hint(f"Altimeter · {s.status.calibration}"))
        elif self.section == 4:
            fields = [
                row([self.select("servo", "Servo", enumerate(SERVOS)), self.numeric("angle", "Angle °")]),
                send("Set servo", "servo", "servo", "angle", enabled=linked),
                row(
                    [self.numeric("motor", "DC value"), send("Set DC motor", "dc", "motor", enabled=linked)]
                ),
                row(
                    [
                        self.select("camera", "Camera", ((1, "Camera 1"), (2, "Camera 2"))),
                        send("Toggle", "camera", "camera", enabled=linked),
                        send("Status", "camera_status", enabled=linked),
                    ],
                    gap=6,
                ),
                row(
                    [
                        self.select("device", "Mechanism", enumerate(RELEASES)),
                        send("Activate…", "release", "device", kind="danger", enabled=linked),
                    ]
                ),
            ]
        else:

            async def edit_message(e):
                self.edit["custom"] = e.control.value

            message = ft.TextField(
                label="Custom message",
                **input_colors(p),
                value=self.edit["custom"],
                expand=True,
                on_change=edit_message,
                height=54,
            )
            fields = [
                hint("Joystick · sensitivity and polling interval (ms)"),
                row(
                    [
                        self.numeric("delta", "Sensitivity"),
                        self.numeric("period", "Interval"),
                        send("Apply", "tuning", "delta", "period"),
                    ]
                ),
                send(
                    "Stop forwarding" if s.forwarding else "Enable joystick forwarding…",
                    "end_forward" if s.forwarding else "forward",
                    enabled=s.forwarding
                    or bool(linked and not s.stopped and s.joystick and s.status.control == "MANUAL"),
                    kind="tint",
                ),
                hint(
                    "Manual confirmation required · joystick buttons use "
                    + self.cfg.ids_for("release", joystick=True)
                    + " IDs."
                ),
                row(
                    [
                        message,
                        button(
                            p,
                            "",
                            call(self.text_pad, message),
                            icon=ft.Icons.KEYBOARD,
                            width=48,
                            tip="Touch keyboard",
                        ),
                        send("Send…", "custom", "custom", enabled=linked),
                    ],
                    gap=6,
                ),
                row(
                    [
                        send("Restart CPU…", "reset_processor", grow=True, enabled=linked, kind="danger"),
                        send("Reset data…", "reset_data", grow=True, kind="danger"),
                    ]
                ),
            ]
        if not linked and self.section not in (0, 5):
            fields.insert(0, hint("Open a source under Connection to send commands."))
        return fields

    def _layout(self, w, h):
        p = self.p
        self.look.style(self.page)
        self.header = Header(self.page, self.look, "Operator", w, self.rebuild)
        pad = 14 if w >= 1250 else 9
        avail, body_h = w - 2 * pad, max(338, h - self.header.height - 2 * pad)
        wide = w >= 1360
        narrow = w < 880
        nav_w = min(255, int(0.15 * w)) if wide else 172
        vertical = not narrow
        rail = [
            button(
                p,
                name,
                call(self.switch, i),
                icon=icon if nav_w >= 190 or narrow else None,
                kind="tint" if i == self.section else "plain",
                height=52,
                size=16,
            )
            for i, (name, icon) in enumerate(SECTIONS)
        ]
        tasks = box(
            p,
            ft.Column(
                rail,
                spacing=5,
                scroll=ft.ScrollMode.AUTO,
                horizontal_alignment=ft.CrossAxisAlignment.STRETCH,
            ),
            nav_w,
            body_h,
            10,
        )
        form_w = (
            min(500, int(w * 0.27)) if wide else (avail if narrow else min(455, max(345, int(w * 0.36))))
        )
        self.subtitle = label("", 14, p.quiet, max_lines=2)
        self.form = ft.ListView(expand=True, spacing=8, padding=ft.Padding.only(top=7, bottom=5))
        task = box(
            p,
            ft.Column(
                [
                    row(
                        [label(SECTIONS[self.section][0], 21, p.text, BOLD, expand=True), self.subtitle],
                        gap=4,
                    ),
                    self.form,
                ],
                spacing=9,
            ),
            form_w,
            body_h if vertical else max(280, body_h - 116),
            15,
        )
        log_w = (
            (avail - nav_w - form_w - 3 * pad) // 2
            if wide
            else (avail if narrow else avail - nav_w - form_w - 2 * pad)
        )
        self.panes = []

        def log(satellite, height):
            pane = LogPane(self, satellite, log_w, height)
            self.panes.append(pane)
            pane.render()
            return pane.control

        if wide:
            body = row([tasks, task, log(False, body_h), log(True, body_h)], gap=pad)
        else:
            tab_names = ["Task", "Station", "Payload"] if narrow else ["Station", "Payload"]
            tabs = row(
                [
                    button(
                        p,
                        name,
                        call(self.show_tab, i),
                        expand=True,
                        kind="tint" if self.tab == i else "normal",
                    )
                    for i, name in enumerate(tab_names)
                ]
            )
            if narrow:
                body = ft.Column(
                    [
                        row(rail, scroll=ft.ScrollMode.AUTO, gap=5),
                        tabs,
                        task if self.tab == 0 else log(self.tab == 2, max(280, body_h - 116)),
                    ],
                    spacing=6,
                    scroll=ft.ScrollMode.AUTO,
                )
            else:
                if self.tab > 1:
                    self.tab = 0
                logs = ft.Column([tabs, log(self.tab == 1, body_h - 56)], spacing=8)
                body = row([tasks, task, logs], gap=pad)
        self.form_key = None
        self.progress = label("", 18, p.role("logs", "overlay_text", p.text), BOLD)
        self.mask = ft.Container(
            box(
                p,
                ft.Column(
                    [
                        self.progress,
                        ft.ProgressBar(color=p.accent),
                        button(p, "Disconnect…", call(self.request, "disconnect"), kind="danger"),
                    ],
                    tight=True,
                    spacing=18,
                ),
                pad=24,
                w=min(450, avail),
            ),
            alignment=ft.Alignment.CENTER,
            bgcolor=p.role("logs", "overlay_background", ft.Colors.with_opacity(0.88, p.bg)),
            visible=self.state.transfer is not None,
            left=0,
            right=0,
            top=0,
            bottom=0,
        )
        self.root.controls = [
            self.header.control,
            ft.Stack([ft.Container(body, padding=pad), self.mask], expand=True),
        ]

    def refresh(self, force=False):
        s = self.source.snapshot()
        if s.generation != self.state.generation and self.held:
            self.held.clear()
            self.geometry = None
        self.state = s
        if self.confirmation and (
            s.generation != self.confirmation.generation
            or (s.transfer is not None and self.confirmation.action != "disconnect")
            or (self.confirmation.action == "forward" and self.confirmation.args != (s.forward_epoch,))
        ):
            self.page.pop_dialog()
            self.confirmation = None
        wh = (int(self.page.width or 1200), int(self.page.height or 650))
        geometry = (*wh, self.look.name)
        if self.geometry != geometry:
            self.geometry = geometry
            self._layout(*wh)
        self.header.show(s, self.cfg.stale)
        key = (
            s.ports,
            s.connection,
            s.stopped,
            s.status.control,
            s.status.calibration,
            s.profile_info,
            s.pressure_reference,
            s.pressure_locked,
            s.forwarding,
            s.joystick is None,
            self.section,
        )
        if self.form_key != key:
            self.form_key = key
            self.form.controls = self._fields()
        self.mask.visible = s.transfer is not None
        if self.mask.visible:
            self.progress.value = f"Receiving log · {s.transfer} " + (
                "line" if s.transfer == 1 else "lines"
            )
        self.subtitle.value = (
            "File error"
            if s.recording_error
            else f"SIMP · {s.pressure_count}"
            if s.pressure_count is not None
            else "Recording"
            if s.writing
            else "Ready"
            if s.connection
            else "Offline"
        )
        self.subtitle.color = self.p.danger if s.recording_error else self.p.quiet
        for pane in self.panes:
            pane.render()
