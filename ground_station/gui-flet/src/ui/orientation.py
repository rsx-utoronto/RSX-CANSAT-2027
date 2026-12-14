"""Procedural flight indicators. Inputs are readings, never commands."""

import math

import flet as ft
import flet.canvas as cv

from .common import box, button, call, row, value_text
from .draw import Pen


def horizon(pen, p, cx, cy, radius, angles):
    bank, pitch, _ = angles or (0, 0, 0)
    angle = math.radians(-bank)
    c, s = math.cos(angle), math.sin(angle)
    offset = max(-0.96, min(0.96, pitch / 50))

    def roll(x, y):
        return cx + radius * (x * c - y * s), cy + radius * (x * s + y * c)

    pen.dot(cx, cy, radius, "#42799F" if angles else p.raised)
    start = math.asin(offset)
    arc = [start + (math.pi - 2 * start) * i / 48 for i in range(49)]
    edge = [roll(math.cos(a), math.sin(a)) for a in arc]
    pen.polygon(edge, "#815439" if angles else p.raised)
    pen.segment(*edge[0], *edge[-1], "#F2FAFD" if angles else p.line, 2)
    if angles:
        for degree in range(-90, 91, 5):
            y = (pitch - degree) / 50
            if not degree or abs(y) > 0.66:
                continue
            major = degree % 10 == 0
            x = 0.23 if major else 0.12
            pen.segment(*roll(-x, y), *roll(x, y), "#EEF8FF", 1.6 if major else 1)
            if major and radius >= 48:
                for side in (-1, 1):
                    pen.word(
                        *roll(side * 0.39, y),
                        f"{degree:+d}",
                        "#FFFFFF",
                        min(13, max(9, radius * 0.135)),
                        center=True,
                        bold=True,
                    )

        def tick(deg, length):
            a = math.radians(deg)
            return cx + length * radius * math.sin(a), cy - length * radius * math.cos(a)

        pen.curve([tick(deg, 0.96) for deg in range(-60, 61, 3)], "#E3EFF6", 1)
        for deg in (-60, -45, -30, -20, -10, 0, 10, 20, 30, 45, 60):
            start = 0.84 if deg % 30 == 0 else 0.89
            pen.segment(*tick(deg, start), *tick(deg, 0.97), "#FFFFFF", 2 if deg % 30 == 0 else 1)
        a = max(-60, min(60, bank))
        pen.polygon([tick(a, 0.96), tick(a - 5, 0.78), tick(a + 5, 0.78)], "#FFD16C")
    pen.dot(cx, cy, radius, p.line, 2)
    for side in (-1, 1):
        pen.segment(cx + side * radius * 0.68, cy, cx + side * radius * 0.21, cy, "#FFD16C", 4)
    pen.dot(cx, cy, 4, "#FFD16C")
    if not angles:
        pen.word(cx, cy - 17, "NO ATT", p.text, 12, center=True, bold=True)


def stick(pen, p, x, y, r, axes):
    pen.dot(x, y, r, p.bg)
    pen.dot(x, y, r, p.line, 1.5)
    pen.segment(x - r, y, x + r, y, p.line)
    pen.segment(x, y - r, x, y + r, p.line)
    if axes:
        dx, dy = axes[:2]
        scale = max(1, math.hypot(dx, dy))
        pen.dot(x + dx * r / scale, y + dy * r / scale, 5, p.accent)


class Instruments:
    def __init__(self, owner, w, h):
        self.owner = owner
        self.w, self.h = w, h
        self.canvas = cv.Canvas(width=w, height=h)
        self.control = box(
            owner.p,
            ft.Container(
                self.canvas, on_click=call(owner.expand, "attitude"), tooltip="Open payload orientation"
            ),
            w,
            h,
        )

    def render(self):
        p, w, h = self.owner.p, self.w, self.h
        state = self.owner.state
        pkt = state.flight.latest
        angles = state.flight.pose.angles or state.flight.pose.integrated
        pen = Pen()
        pen.word(16, 25, "Attitude", p.text, 19, bold=True)
        pen.arrow((w - 25, 29), (w - 15, 19), p.quiet, 7)
        pen.arrow((w - 25, 29), (w - 29, 33), p.quiet, 7)
        r = max(30, min((h - 208) / 2, w * 0.36))
        if angles and w > 232:
            pen.word(w - 44, 25, f"HDG {round(angles[2]) % 360:03d}°", p.quiet, 14, bold=True, right=True)
        horizon(pen, p, w / 2, 49 + r, r, angles)
        for i, name in enumerate("RPY"):
            value = f"{angles[i]:.0f}°" if angles else "—"
            pen.word(w * (i + 0.5) / 3, 69 + 2 * r, f"{name} {value}", p.text, 15, center=True, bold=True)
        temp = pkt.values["TEMPERATURE"] if pkt else None
        pressure = pkt.values["PRESSURE"] if pkt else None
        fields = [
            ("Temperature", value_text(temp) + " °C"),
            ("Pressure", value_text(pressure / 1000 if pressure is not None else None, 2) + " kPa"),
        ]
        for i, (name, value) in enumerate(fields):
            y = h - 107 + i * 36
            pen.segment(15, y - 18, w - 15, y - 18, p.line)
            pen.word(16, y, name, p.quiet, 14)
            pen.word(w - 16, y, value, p.text, 15, bold=True, right=True)
        pen.segment(15, h - 52, w - 15, h - 52, p.line)
        stick(pen, p, 35, h - 26, 17, state.joystick)
        pen.word(62, h - 26, "R/P/Y" if state.joystick else "Joystick", p.quiet, 13)
        pen.word(
            w - 16,
            h - 26,
            "  ".join(f"{v:+.2f}" for v in state.joystick) if state.joystick else "Off",
            p.accent if state.joystick else p.quiet,
            12 if w < 285 else 14,
            bold=True,
            right=True,
        )
        self.canvas.shapes = pen.items


# Local axes: starboard, nose, up. Faces use a simple depth sort after rotation.
BODY = [
    (
        "blue",
        [
            (-1.9, -0.18, 0),
            (-1.78, 0.23, 0.04),
            (0, 0.62, 0.12),
            (1.78, 0.23, 0.04),
            (1.9, -0.18, 0),
            (0, -0.1, 0.07),
        ],
    ),
    (
        "raised",
        [
            (-0.77, -1.55, 0.02),
            (-0.64, -1.32, 0.06),
            (0, -1.08, 0.09),
            (0.64, -1.32, 0.06),
            (0.77, -1.55, 0.02),
        ],
    ),
    (
        "text",
        [
            (0, 1.73, 0),
            (-0.25, 0.65, 0.05),
            (-0.15, -0.6, 0),
            (0, -1.68, 0),
            (0.15, -0.6, 0),
            (0.25, 0.65, 0.05),
        ],
    ),
    ("accent", [(0, 1.73, 0.02), (-0.25, 0.65, 0.07), (0, -1.68, 0.07), (0, 0.51, 0.27)]),
    ("blue", [(0, 1.73, 0.02), (0.25, 0.65, 0.07), (0, -1.68, 0.07), (0, 0.51, 0.27)]),
    ("selected", [(0, 1.15, 0.18), (-0.13, 0.5, 0.26), (0, 0.18, 0.3), (0.13, 0.5, 0.26)]),
    ("amber", [(0, -1.57, 0.11), (0, -1.6, 0.73), (0, -0.93, 0.13)]),
]


def rotate(point, bank, pitch, heading):
    def turn(a, b, deg):
        c, s = math.cos(math.radians(deg)), math.sin(math.radians(deg))
        return a * c - b * s, a * s + b * c

    x, y, z = point
    x, z = turn(x, z, -bank)
    y, z = turn(y, z, pitch)
    x, y = turn(x, y, -heading)
    return x, y, z


class Aircraft:
    def __init__(self, owner, w, h):
        self.owner, self.w, self.h = owner, w, h - 60
        self.azimuth, self.tilt = 25, 34
        self.gyro = False
        self.opacity = ()
        self.canvas = cv.Canvas(width=w, height=self.h)
        p = owner.p
        self.toggle = button(p, "Source: auto", call(self.change_source), icon=ft.Icons.SENSORS)
        self.control = box(
            p,
            ft.Column(
                [
                    ft.GestureDetector(
                        content=self.canvas,
                        on_pan_update=self.orbit,
                        drag_interval=25,
                        on_double_tap=call(self.reset),
                    ),
                    row(
                        [self.toggle, button(p, "Reset view", call(self.reset))],
                        alignment=ft.MainAxisAlignment.CENTER,
                    ),
                ],
                spacing=3,
            ),
            w,
            h,
        )

    def change_source(self):
        self.gyro = not self.gyro
        self.toggle.content = "Source: gyro" if self.gyro else "Source: auto"
        self.render()

    def reset(self):
        self.azimuth, self.tilt = 25, 34
        self.render()

    async def orbit(self, e):
        if e.local_delta:
            self.azimuth += 0.55 * e.local_delta.x
            self.tilt = min(89, max(-89, self.tilt + 0.55 * e.local_delta.y))
            self.render()

    def ages(self):
        pose = self.owner.data.pose
        now = self.owner.vector_time
        return tuple(
            round(ind.opacity(now), 2) for ind in (pose.accel_arrow, pose.speed_arrow, pose.yaw_arrow)
        )

    def aging(self):
        return self.ages() != self.opacity

    def render(self):
        pen = Pen()
        pose = self.owner.data.pose
        self.opacity = self.ages()
        p, w, h = self.owner.p, self.w, self.h

        def color(role, fallback):
            return p.role("visualization", role, fallback)

        self.control.bgcolor = color("background", p.card)
        derived = self.gyro or not pose.angles
        angles = pose.integrated if derived else pose.angles
        origin = (w / 2, h / 2 + 4)
        scale = max(18, min(w - 32, h - 102) * 0.22)

        def camera(v):
            x, y, z = rotate(v, 0, self.tilt, self.azimuth)
            return origin[0] + scale * x, origin[1] - scale * z, y

        def project(v):
            return camera(rotate(v, *(angles or (0, 0, 0))))

        for j in range(-6, 7):
            for i in range(2):
                a = [j * 0.65, -4, -0.66]
                b = [j * 0.65, 4, -0.66]
                if i:
                    a[0], a[1], b[0], b[1] = a[1], a[0], b[1], b[0]
                pen.segment(*camera(a)[:2], *camera(b)[:2], color("grid", p.line))
        layers = []
        materials = (
            "main_wing_fill",
            "tailplane_fill",
            "fuselage_fill",
            "fuselage_fill",
            "aircraft_detail",
            "cockpit_fill",
            "vertical_fin_fill",
        )
        for idx, (material, vertices) in enumerate(BODY):
            points = [project(v) for v in vertices]
            layers.append((sum(q[2] for q in points) / len(points), idx, [q[:2] for q in points]))
        for _, idx, pts in layers:
            pen.polygon([(x + 4, y + 6) for x, y in pts], color("shadow", "#14000000"))
        for _, idx, pts in sorted(layers, reverse=True):
            pen.polygon(pts, color(materials[idx], getattr(p, BODY[idx][0])))
            edge = "cockpit_outline" if idx == 5 else "aircraft_outline"
            pen.curve(pts + pts[:1], color(edge, p.card), 1.5)
        for side in (-1, 1):
            pen.segment(
                *project((side * 0.86, 0.29, 0.06))[:2],
                *project((side * 0.95, -0.12, 0.04))[:2],
                color("panel_line", p.card),
                1,
            )
            x, y = project((side * 0.75, 0.1, 0.08))[:2]
            pen.dot(x, y, scale * 0.052, color("engine_fill", p.card))
            pen.dot(x, y, scale * 0.052, color("engine_outline", p.quiet), 1)
        for j in range(-15, 16):
            pen.segment(
                *project((0, j * 0.16, 0.31))[:2],
                *project((0, j * 0.16 + 0.08, 0.31))[:2],
                color("midline", p.quiet),
                1.5,
            )
        vectors = (
            (pose.accel_arrow.vector, color("accel", p.blue), "Acceleration", "m/s²", 12, project),
            (pose.speed_arrow.vector, color("speed", p.accent), "Speed", "m/s", 14, camera),
        )
        for i, (vec, ink, name, unit, cap, fn) in enumerate(vectors):
            opacity = self.opacity[i]
            length = math.hypot(*vec) if vec and opacity else None
            if length:
                multiplier = min(1.8 / cap, 1.8 / length)
                endpoint = fn(tuple(x * multiplier for x in vec))[:2]
                pen.arrow(origin, endpoint, ft.Colors.with_opacity(opacity, ink), 14)
            pen.word(
                16,
                h - 48 + 23 * i,
                f"{name}  {value_text(length, 2)} {unit}",
                ink if opacity else color("muted", p.quiet),
                15,
                bold=True,
            )
        yaw = pose.yaw_arrow.vector[2] if pose.yaw_arrow.vector and self.opacity[2] else None
        if yaw:
            angle = max(-2.4, min(2.4, yaw * 0.15))
            pts = [
                camera((0.8 * math.cos(angle * i / 12), 0.8 * math.sin(angle * i / 12), 0.72))[:2]
                for i in range(13)
            ]
            shade = ft.Colors.with_opacity(self.opacity[2], p.amber)
            pen.curve(pts, shade)
            pen.arrow(pts[-2], pts[-1], shade)
        source = ("Gyro estimate" if derived else "Quaternion") if angles else "Waiting for attitude"
        pen.word(16, 24, source, color("title", p.text), 19, bold=True)
        if angles:
            pen.word(
                16,
                51,
                "   ".join(f"{name} {v:.1f}°" for name, v in zip("RPY", angles)),
                color("subtitle", p.quiet),
            )
        if w >= 550:
            pen.word(
                w - 16, 24, "Drag to orbit  ·  Double tap to reset", color("label", p.quiet), 14, right=True
            )
            pen.word(w - 16, h - 25, f"Yaw  {value_text(yaw)} °/s", p.amber, 16, right=True)
            pen.word(
                w - 16,
                h - 48,
                pose.speed_source if self.opacity[1] else "—",
                color("muted", p.quiet),
                right=True,
            )
        self.canvas.shapes = pen.items
