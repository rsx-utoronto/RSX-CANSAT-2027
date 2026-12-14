"""Mission-time navigation and a single renderer for single, multiple and twin Y scales."""

import math
from dataclasses import dataclass, replace
from itertools import pairwise

import flet as ft
import flet.canvas as cv

from flight.telemetry import ANGULAR, GYRO, XYZ

from .chart_tools import axes_dialog, export_dialog
from .common import BOLD, box, button, call, label, row, value_text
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


def chart_data(data, index, freeze=True):
    if index == 0 and freeze and data.approach:
        last = data.approach[-1]
        return replace(
            data,
            packets=data.approach,
            current=last,
            changes=tuple((t, name) for t, name in data.changes if t <= last.timeline),
        )
    return data


def clipped_curves(points, top, bottom):
    """Clip to the graph, not the outer card (which also contains labels)."""
    if not points:
        return
    result = []
    for a, b in pairwise(points):
        if max(a[1], b[1]) < top or min(a[1], b[1]) > bottom:
            if result:
                yield result
                result = []
            continue

        def edge(point, other):
            x, y = point
            if top <= y <= bottom:
                return point
            level = top if y < top else bottom
            return x + (other[0] - x) * (level - y) / (other[1] - y), level

        start, end = edge(a, b), edge(b, a)
        if not result:
            result.append(start)
        result.append(end)
        if end != b:
            yield result
            result = []
    if result:
        yield result
    if len(points) == 1 and top <= points[0][1] <= bottom:
        yield points


class Navigation:
    def __init__(self, duration=50):
        self.duration = duration
        self.reset()

    def reset(self):
        self.windows = {}
        self.axes = {}
        self.freeze = True
        self.mode = "Inspect"
        self.span = self.duration
        self.anchor = None
        self.selection = None

    def unpin(self):
        """A replay seek need not discard manually chosen scales."""
        self.selection = self.anchor = None

    def interval(self, data, index=None):
        if index in self.windows:
            return self.windows[index]
        first = data.packets[0].timeline if data.packets else 0
        last = data.packets[-1].timeline if data.packets else first
        right = max(first + self.span, last)
        if self.anchor is not None:
            right = min(right, max(first + self.span, self.anchor))
        return right - self.span, right

    def all_points(self, data, index):
        self.selection = None
        if data.packets:
            start, stop = data.packets[0].timeline, data.packets[-1].timeline
            self.windows[index] = (start, max(start + 0.001, stop))
        for j in (0, 1):
            self.axes.pop((index, j), None)

    def inspect(self, data, ratio, index=None):
        if not data.packets:
            return
        lo, hi = self.interval(data, index)
        target = lo + min(1, max(0, ratio)) * (hi - lo)
        visible = (pkt for pkt in data.packets if lo <= pkt.timeline <= hi)
        self.selection = min(visible, key=lambda pkt: abs(pkt.timeline - target), default=None)
        if index not in self.windows:
            self.anchor = hi

    def zoom(self, data, factor, index=None):
        lo, hi = self.interval(data, index)
        midpoint = self.selection.timeline if self.selection else (lo + hi) / 2
        if index in self.windows:
            span = min(1e10, max(0.001, (hi - lo) * factor))
            start = max(0, midpoint - span / 2)
            self.windows[index] = (start, start + span)
        else:
            self.span = min(86400, max(0.05, self.span * factor))
            self.anchor = midpoint + self.span / 2

    def pan(self, data, fraction, index=None):
        self.selection = None
        if index in self.windows:
            lo, hi = self.windows[index]
            start = max(0, lo + (hi - lo) * fraction)
            self.windows[index] = (start, start + hi - lo)
        else:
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
        self.background = p.role("graph", "background", p.card)
        self.drag = None
        self.drag_box = None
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
        if expanded:
            top.expand = True
            actions = []
            if index == 0:
                self.freeze_button = button(
                    p,
                    "",
                    call(self.change_freeze),
                    width=47,
                    icon=ft.Icons.PAUSE,
                    tip="Freeze altitude on landing",
                )
                actions.append(self.freeze_button)
            self.mode_button = button(
                p,
                owner.nav.mode if w > 605 else "",
                call(self.change_mode),
                width=112 if w > 605 else 47,
                icon=ft.Icons.TOUCH_APP,
                tip="Chart gesture mode",
            )
            actions.extend(
                [
                    self.mode_button,
                    button(
                        p,
                        "Axes" if w > 500 else "",
                        call(axes_dialog, self),
                        icon=ft.Icons.TUNE,
                        width=None if w > 500 else 47,
                        tip="Axes",
                    ),
                    button(
                        p,
                        "Export" if w > 520 else "",
                        call(export_dialog, self),
                        icon=ft.Icons.DOWNLOAD,
                        width=None if w > 520 else 47,
                        tip="Export",
                    ),
                ]
            )
            top = row([top, *actions], gap=4, height=48)
        self.image = ft.Screenshot(
            content=ft.Container(self.canvas, bgcolor=self.background, width=w, height=self.h)
        )
        gesture = ft.GestureDetector(
            content=self.image,
            width=w,
            height=self.h,
            on_tap_up=self.tap,
            on_pan_start=self.begin,
            on_pan_update=self.drag_move,
            on_pan_end=self.finish,
            on_pan_cancel=self.cancel,
            drag_interval=32,
            on_scroll=self.scroll,
            on_double_tap=call(owner.expand, index),
        )
        self.control = box(p, ft.Column([top, gesture], spacing=0), w, h)

    @property
    def data(self):
        return chart_data(self.owner.data, self.index, self.owner.nav.freeze)

    def change_freeze(self):
        nav = self.owner.nav
        nav.freeze = not nav.freeze
        nav.windows.pop(self.index, None)
        nav.anchor = nav.selection = None
        self.owner.paint()

    def change_mode(self):
        modes = ("Inspect", "Pan", "Box zoom")
        nav = self.owner.nav
        nav.mode = modes[(modes.index(nav.mode) + 1) % len(modes)]
        self.render()

    def point(self, e):
        if e.local_position:
            x = e.local_position.x
            y = e.local_position.y
            return (min(self.right, max(self.left, x)), min(self.bottom, max(self.top, y)))

    async def begin(self, e):
        if point := self.point(e):
            self.drag = point, self.limits, self.scales

    async def drag_move(self, e):
        nav = self.owner.nav
        if not self.expanded or nav.mode == "Inspect":
            await self.pick(e)
            return
        if not self.drag or not (end := self.point(e)):
            return
        start, (lo, hi), scales = self.drag
        nav.selection = None
        if nav.mode == "Pan":
            dx = (end[0] - start[0]) / (self.right - self.left)
            dy = (end[1] - start[1]) / (self.bottom - self.top)
            start_s = max(0, lo - dx * (hi - lo))
            nav.windows[self.index] = (start_s, start_s + hi - lo)
            for i, scale in enumerate(scales):
                shift = dy * (scale.high - scale.low)
                nav.axes[(self.index, i)] = (scale.low + shift, scale.high + shift)
        else:
            self.drag_box = start, end
        self.owner.paint()

    async def finish(self, e):
        if self.drag_box and self.drag:
            nav = self.owner.nav
            (x1, y1), (x2, y2) = self.drag_box
            _, (lo, hi), scales = self.drag
            if abs(x1 - x2) > 8 and abs(y1 - y2) > 8:
                a, b = sorted(lo + (x - self.left) / (self.right - self.left) * (hi - lo) for x in (x1, x2))
                if b - a >= 0.001:
                    nav.windows[self.index] = a, b
                for i, scale in enumerate(scales):
                    a, b = sorted(
                        scale.high - (y - self.top) / (self.bottom - self.top) * (scale.high - scale.low)
                        for y in (y1, y2)
                    )
                    if b - a >= 1e-10:
                        nav.axes[(self.index, i)] = a, b
        await self.cancel(e)

    async def cancel(self, e):
        self.drag = self.drag_box = None
        self.owner.paint()

    async def tap(self, e):
        if not self.expanded and not self.owner.compact:
            self.owner.expand(self.index)
        else:
            await self.pick(e)

    async def pick(self, e):
        point = e.local_position
        if point:
            self.owner.nav.inspect(self.data, (point.x - self.left) / (self.right - self.left), self.index)
            self.owner.paint()

    async def scroll(self, e):
        self.owner.navigate("zoom", 0.75 if e.scroll_delta.y < 0 else 4 / 3)

    def render(self):
        p = self.owner.p
        data, nav = self.data, self.owner.nav
        self.limits = lo, hi = nav.interval(data, self.index)
        span = hi - lo
        self.visible = samples = tuple(s for s in data.packets if lo <= s.timeline <= hi)
        selected = nav.selection
        if selected and not lo <= selected.timeline <= hi:
            selected = None
        if self.expanded:
            if self.w > 605:
                self.mode_button.content = nav.mode
            else:
                self.mode_button.content.icon = {
                    "Inspect": ft.Icons.TOUCH_APP,
                    "Pan": ft.Icons.PAN_TOOL,
                    "Box zoom": ft.Icons.ZOOM_IN,
                }[nav.mode]
            self.mode_button.tooltip = f"{nav.mode} · tap to change gesture"
            if self.index == 0:
                self.freeze_button.visible = bool(data.approach)
                self.freeze_button.content.icon = ft.Icons.PLAY_ARROW if nav.freeze else ft.Icons.PAUSE
                self.freeze_button.tooltip = "Show live altitude" if nav.freeze else "Hold landing approach"
        sample = selected or (samples[-1] if samples else None)
        g = self.graph
        pen = Pen()
        colors = tuple(p.trace(i) for i in range(3))
        axis = p.role("graph", "axis_text", p.quiet)
        pen_width = p.role("graph", "pen_width", 3 if self.hero else 2.4)
        y_top = 69 if self.hero else 39
        if self.expanded:
            y_top += 22
            pen.word(17, y_top - 19, f"{g.title}  {g.unit}   /   Time (s)", axis, 13, bold=True)
        y_end = self.h - 30
        x0, x1 = self.left, self.right
        self.top, self.bottom = y_top, y_end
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
                    "Inspecting"
                    if selected
                    else ("Landing held" if data.approach and nav.freeze else f"{span:g} s window"),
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
        for j, scale in enumerate(scales):
            if manual := nav.axes.get((self.index, j)):
                step = (manual[1] - manual[0]) / nrows
                scales[j] = Scale(*manual, max(0, min(9, 2 - math.floor(math.log10(step)))))
        self.scales = scales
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
                    colors[j] if dual else axis,
                    size,
                    right=not j,
                )
        nx = max(2, min(10, int((x1 - x0) / 93)))
        if span >= 10:
            nx = next((n for n in range(nx, 1, -1) if span % n == 0), nx)
        for i in range(nx + 1):
            x = x0 + i * (x1 - x0) / nx
            v = lo + span * i / nx
            pen.segment(x, y_top, x, y_end, p.line)
            digits = min(6, max(0, math.ceil(-math.log10(span / nx)) + 1)) if span / nx < 2 else 0
            text = f"{v:.{digits}f}s"
            pen.word(x, y_end + 16, text, axis, size, center=i < nx or dual, right=i == nx and not dual)

        def x_at(seconds):
            return x0 + (seconds - lo) / span * (x1 - x0)

        if self.index == 0:
            previous_label = -100
            for at, name in data.changes:
                if not lo <= at <= hi:
                    continue
                x = x_at(at)
                pen.segment(
                    x,
                    y_top,
                    x,
                    y_end,
                    p.role("graph", "marker_line", ft.Colors.with_opacity(0.5, p.amber)),
                    1,
                )
                if x - previous_label > 83 and x + 92 < x1 and height > 105:
                    event = next((s for s in samples if s.timeline >= at), None)
                    altitude = event.values["ALTITUDE"] if event else None
                    caption = name.replace("_", " ").title()
                    fill = p.role("graph", "marker_fill", None)
                    if fill:
                        height_px = 36 if self.expanded else 20
                        pen.rect(x + 2, y_top, 82, height_px, fill, 3)
                        pen.segment(x + 2, y_top, x + 84, y_top, p.role("graph", "marker_border", p.amber))
                    pen.word(x + 4, y_top + 10, caption, p.role("graph", "marker_label", p.amber), 12)
                    if altitude is not None and self.expanded:
                        pen.word(
                            x + 4,
                            y_top + 26,
                            f"{altitude:.2f} m",
                            p.role("graph", "marker_value", p.text),
                            11,
                        )
                    previous_label = x

        def line(points, color):
            for run in clipped_curves(points, y_top, y_end):
                pen.curve(run, color, pen_width)

        seen = False
        for i, key in enumerate(keys):
            coords = []
            scale = scales[i] if dual else scales[0]
            color = colors[i]
            prev = None
            for pkt in samples:
                v = pkt.values[key]
                if v is None or (prev is not None and pkt.serial > prev + 1):
                    line(coords, color)
                    coords = []
                prev = pkt.serial
                if v is None:
                    continue
                seen = True
                coords.append((x_at(pkt.timeline), scale.project(v, y_top, y_end)))
            line(coords, color)
            if coords and not selected and y_top <= coords[-1][1] <= y_end:
                pen.dot(*coords[-1], 3.5, color)
            if selected and lo <= selected.timeline <= hi:
                x = x_at(selected.timeline)
                if not i:
                    pen.segment(x, y_top - 3, x, y_end, p.amber, 2)
                if selected.values[key] is not None and scale.low <= selected.values[key] <= scale.high:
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
        if self.drag_box:
            (x1, y1), (x2, y2) = self.drag_box
            pen.rect(
                min(x1, x2), min(y1, y2), abs(x1 - x2), abs(y1 - y2), ft.Colors.with_opacity(0.3, p.accent)
            )
        self.canvas.shapes = pen.items
