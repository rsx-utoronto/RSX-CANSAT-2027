"""Mission-time navigation and a single renderer for single, multiple and twin Y scales."""

import math
from dataclasses import dataclass

import flet as ft
import flet.canvas as cv

from flight.telemetry import ANGULAR, GYRO, XYZ

from .common import BOLD, box, call, label, row, value_text
from .draw import Pen


@dataclass(frozen=True)
class Graph:
    title: str
    keys: tuple
    legends: tuple
    unit: str


GRAPHS = (
    Graph("Altitude", ("ALTITUDE",), ("",), "m"),
    Graph("Battery", ("VOLTAGE", "CURRENT"), ("V", "mA"), ""),
    Graph("Acceleration", XYZ, ("X", "Y", "Z"), "m/s²"),
    Graph("Angular rate", GYRO, ("R", "P", "Y"), "°/s"),
    Graph("Angular acceleration", ANGULAR, ("R", "P", "Y"), "°/s²"),
)


@dataclass(frozen=True)
class Scale:
    low: float
    high: float
    precision: int

    @classmethod
    def for_values(cls, values, rows):
        clean = [v for v in values if v is not None]
        if not clean:
            return cls(0, rows, 0)
        a, b = min(clean), max(clean)
        pad = max((b - a) * 0.08, abs(a) * 0.001, 0.005)
        step = (b - a + pad * 2) / rows
        exponent = math.floor(math.log10(step))
        for c in (1, 1.25, 1.5, 2, 2.5, 3, 4, 5, 6, 7.5, 8, 10, 12.5, 15, 20):
            tick = c * 10**exponent
            # Integer ticks when possible, then half-ticks. Allowing a small
            # offset avoids wasting most of the height on asymmetrical data.
            for divisions in (1, 2):
                base = 0 if a == 0 and b > 0 else math.floor((a - pad) * divisions / tick) / divisions
                if (base + rows) * tick >= b + pad:
                    left, right = base * tick, (base + rows) * tick
                    precision = max(0, -exponent)
                    while precision < 8 and any(
                        abs(round(v, precision) - v) > 1e-8 for v in (left, right, tick)
                    ):
                        precision += 1
                    return cls(left, right, precision)
        raise ArithmeticError("No scale")

    def project(self, value, top, bottom):
        return bottom - (value - self.low) / (self.high - self.low) * (bottom - top)

    def format(self, value):
        s = f"{value:z.{self.precision}f}"
        return s if len(s) <= 7 else f"{value:.2g}"


class Navigation:
    def __init__(self, duration=50):
        self.duration = duration
        self.reset()

    def reset(self):
        self.span = self.duration
        self.anchor = None
        self.selection = None

    def interval(self, data):
        first = data.packets[0].seconds if data.packets else 0
        last = data.latest.seconds if data.latest else first
        right = max(first + self.span, last)
        if self.anchor is not None:
            right = min(right, max(first + self.span, self.anchor))
        return right - self.span, right

    def inspect(self, data, ratio):
        if not data.packets:
            return
        lo, hi = self.interval(data)
        target = lo + min(1, max(0, ratio)) * self.span
        self.selection = min(data.packets, key=lambda pkt: abs(pkt.seconds - target))
        self.anchor = hi

    def zoom(self, data, factor):
        lo, hi = self.interval(data)
        midpoint = self.selection.seconds if self.selection else (lo + hi) / 2
        self.span = min(86400, max(1, self.span * factor))
        self.anchor = midpoint + self.span / 2

    def pan(self, data, fraction):
        self.selection = None
        self.anchor = self.interval(data)[1] + self.span * fraction
        self.anchor = self.interval(data)[1]


class Plot:
    def __init__(self, owner, index, w, h, expanded=False):
        self.owner = owner
        self.index = index
        self.graph = graph = GRAPHS[index]
        self.w, self.h = w, h - 48
        self.hero = index == 0 and w > 475 and h > 300
        self.expanded = expanded
        self.left = 61 if w >= 340 else 48
        self.right = w - self.left if index == 1 else w - 20
        self.canvas = cv.Canvas(width=w, height=self.h)
        p = owner.p
        top = ft.Container(
            row(
                [
                    label(graph.title, 20 if w > 400 else 17, p.text, BOLD, expand=True),
                    label(graph.unit, 15, p.quiet),
                    ft.Icon(
                        ft.Icons.CLOSE_FULLSCREEN if expanded else ft.Icons.OPEN_IN_FULL,
                        size=19,
                        color=p.quiet,
                    ),
                ]
            ),
            padding=ft.Padding.symmetric(horizontal=16),
            height=48,
            on_click=call(owner.expand, index),
            ink=True,
        )
        gesture = ft.GestureDetector(
            content=self.canvas,
            width=w,
            height=self.h,
            on_tap_up=self.tap,
            on_horizontal_drag_update=self.pick,
            drag_interval=32,
            on_scroll=self.scroll,
            on_double_tap=call(owner.expand, index),
        )
        self.control = box(p, ft.Column([top, gesture], spacing=0), w, h)

    async def tap(self, e):
        if not self.expanded and not self.owner.compact:
            self.owner.expand(self.index)
        else:
            await self.pick(e)

    async def pick(self, e):
        point = e.local_position
        if point:
            self.owner.nav.inspect(self.owner.data, (point.x - self.left) / (self.right - self.left))
            self.owner.paint()

    async def scroll(self, e):
        self.owner.navigate("zoom", 0.75 if e.scroll_delta.y < 0 else 4 / 3)

    def render(self):
        p = self.owner.p
        data, nav = self.owner.data, self.owner.nav
        lo, hi = nav.interval(data)
        samples = [s for s in data.packets if lo <= s.seconds <= hi]
        selected = nav.selection
        sample = selected or (samples[-1] if samples else None)
        g = self.graph
        pen = Pen()
        colors = (p.accent, p.blue, p.amber)
        y_top = 69 if self.hero else 39
        y_end = self.h - 30
        x0, x1 = self.left, self.right
        height = y_end - y_top
        dual = self.index == 1
        nrows = 6 if height >= 220 else (4 if height >= 120 else (3 if height >= 85 else 2))
        keys = g.keys
        for i, key in enumerate(keys):
            n = sample.values[key] if sample else None
            color = colors[i]
            if self.hero:
                pen.word(17, 23, f"{value_text(n)} m", color, 36, bold=True)
                pen.word(
                    self.w - 20,
                    26,
                    "Inspecting" if selected else f"{nav.span:g} s window",
                    p.amber if selected else p.quiet,
                    15,
                    right=True,
                )
            elif dual:
                pen.word(
                    self.w - 16 if i else 16,
                    11,
                    f"{value_text(n, 0 if i else 2)} {g.legends[i]}",
                    color,
                    18 if self.w >= 340 else 16,
                    right=bool(i),
                    bold=True,
                )
            else:
                pen.word(
                    16 + i * (self.w - 24) / len(keys),
                    11,
                    f"{g.legends[i]} {value_text(n, 2 if self.w >= 345 else 1)}".strip(),
                    color,
                    16 if self.w > 360 else 14,
                    bold=True,
                )

        scales = [
            Scale.for_values((s.values[k] for s in samples for k in group), nrows)
            for group in ([(keys[0],), (keys[1],)] if dual else [keys])
        ]
        size = 13 if self.w > 360 else 11
        for i in range(nrows + 1):
            y = y_top + height * i / nrows
            pen.segment(x0, y, x1, y, p.line)
            for j, scale in enumerate(scales):
                v = scale.high - i / nrows * (scale.high - scale.low)
                pen.word(
                    x1 + 6 if j else x0 - 7,
                    y,
                    scale.format(v),
                    colors[j] if dual else p.quiet,
                    size,
                    right=not j,
                )
        nx = max(2, min(10, int((x1 - x0) / 93)))
        if nav.span >= 10:
            nx = next((n for n in range(nx, 1, -1) if nav.span % n == 0), nx)
        for i in range(nx + 1):
            x = x0 + i * (x1 - x0) / nx
            v = lo + nav.span * i / nx
            pen.segment(x, y_top, x, y_end, p.line)
            text = f"{v:.1f}s" if nav.span <= 8 else f"{v:.0f}s"
            pen.word(x, y_end + 16, text, p.quiet, size, center=i < nx or dual, right=i == nx and not dual)

        def x_at(seconds):
            return x0 + (seconds - lo) / nav.span * (x1 - x0)

        if self.index == 0:
            previous_label = -100
            for at, name in data.changes:
                if not lo <= at <= hi:
                    continue
                x = x_at(at)
                pen.segment(x, y_top, x, y_end, ft.Colors.with_opacity(0.5, p.amber), 1)
                if x - previous_label > 83 and x + 92 < x1 and height > 105:
                    event = next((s for s in samples if s.seconds >= at), None)
                    altitude = event.values["ALTITUDE"] if event else None
                    caption = name.replace("_", " ").title()
                    pen.word(x + 4, y_top + 10, caption, p.amber, 12)
                    if altitude is not None and self.expanded:
                        pen.word(x + 4, y_top + 26, f"{altitude:.2f} m", p.text, 11)
                    previous_label = x
        seen = False
        for i, key in enumerate(keys):
            coords = []
            scale = scales[i] if dual else scales[0]
            color = colors[i]
            prev = None
            for pkt in samples:
                v = pkt.values[key]
                if v is None or (prev is not None and pkt.serial > prev + 1):
                    pen.curve(coords, color, 2.4)
                    coords = []
                prev = pkt.serial
                if v is None:
                    continue
                seen = True
                coords.append((x_at(pkt.seconds), scale.project(v, y_top, y_end)))
            pen.curve(coords, color, 3 if self.hero else 2.4)
            if coords and not selected:
                pen.dot(*coords[-1], 3.5, color)
            if selected and lo <= selected.seconds <= hi:
                x = x_at(selected.seconds)
                if not i:
                    pen.segment(x, y_top - 3, x, y_end, p.amber, 2)
                if selected.values[key] is not None:
                    pen.dot(x, scale.project(selected.values[key], y_top, y_end), 5, color)
        if not seen:
            pen.word(
                (x0 + x1) / 2,
                (y_end + y_top) / 2,
                "No samples" if data.packets else "Waiting for data",
                p.quiet,
                14,
                center=True,
            )
        self.canvas.shapes = pen.items
