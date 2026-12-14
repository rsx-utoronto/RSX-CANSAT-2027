"""A map made of local XYZ images with a vector overlay. No WebView or remote URLs."""

import math

import flet as ft
import flet.canvas as cv

from flight.geo import TILE, resolution

from .common import BOLD, box, button, call, label, row
from .draw import Pen


class MapPane:
    def __init__(self, owner, width, height, expanded=False):
        self.owner = owner
        self.w, self.h = width, height - 48
        self.view = owner.map
        self.initial_zoom = self.view.zoom
        p = owner.p
        self.details = label("", 14, p.quiet)
        title = ft.Container(
            row(
                [
                    label("GPS track", 19, p.text, BOLD, expand=True),
                    self.details,
                    ft.Icon(
                        ft.Icons.CLOSE_FULLSCREEN if expanded else ft.Icons.OPEN_IN_FULL,
                        color=p.quiet,
                        size=19,
                    ),
                ]
            ),
            height=48,
            padding=ft.Padding.symmetric(horizontal=16),
            on_click=call(owner.expand, "map"),
            ink=True,
        )
        self.tiles = ft.Stack(width=width, height=self.h, clip_behavior=ft.ClipBehavior.HARD_EDGE)
        self.graphics = cv.Canvas(width=width, height=self.h)
        self.images = {}
        self.position = label("", 12, "#F0FAFF", BOLD)
        position = ft.Container(
            self.position, bgcolor="#DB0C1822", border_radius=8, padding=8, left=10, bottom=10
        )
        credit = getattr(owner.tiles, "attribution", "")
        self.credit = ft.Container(
            label(credit, 11, "#F0FAFF", max_lines=2),
            tooltip=credit,
            bgcolor="#DB0C1822",
            border_radius=6,
            padding=5,
            right=8,
            bottom=10,
            width=min(256, max(95, width - 218)),
        )
        self.fit = button(
            p, "", call(self.fit_target), icon=ft.Icons.CENTER_FOCUS_STRONG, width=48, tip="Fit target"
        )
        buttons = [
            button(p, "", call(self.zoom, d), icon=icon, width=48, tip=tip)
            for d, icon, tip in ((1, ft.Icons.ADD, "Zoom in"), (-1, ft.Icons.REMOVE, "Zoom out"))
        ]
        buttons += [
            button(p, "", call(self.recenter), icon=ft.Icons.MY_LOCATION, width=48, tip="Follow GPS"),
            self.fit,
        ]
        gestures = ft.GestureDetector(
            content=self.graphics,
            on_scale_start=self.scale_start,
            on_scale_update=self.drag,
            on_scroll=self.scroll,
            on_tap_up=self.tap,
            on_double_tap=call(self.recenter),
            drag_interval=24,
        )
        self.surface = ft.Stack(
            [self.tiles, gestures, position, self.credit, ft.Column(buttons, spacing=6, top=8, right=9)],
            width=width,
            height=self.h,
            clip_behavior=ft.ClipBehavior.HARD_EDGE,
        )
        self.control = box(p, ft.Column([title, self.surface], spacing=0), width, height)

    def markers(self, x, y):
        result = []
        if self.owner.data.trail:
            start = self.owner.data.trail[0]
            if math.dist((x, y), self.view.local(start, self.w, self.h)) <= 23:
                result.append(f"Start · {start[0]:.7f}, {start[1]:.7f}")
        if target := self.owner.state.target:
            distance = math.dist((x, y), self.view.local(target[:2], self.w, self.h))
            radius = target[2] / resolution(self.view.center[0], self.view.zoom)
            if distance <= max(radius, 23) or abs(distance - radius) < 12:
                result.append(f"Target · {target[0]:.7f}, {target[1]:.7f}\nRadius · {target[2]:g} m")
        return result

    async def tap(self, e):
        if not e.local_position:
            return
        if markers := self.markers(e.local_position.x, e.local_position.y):
            page, p = self.owner.page, self.owner.p
            page.show_dialog(
                ft.AlertDialog(
                    title=label("GPS markers", 20, p.text, BOLD),
                    bgcolor=p.card,
                    content=ft.Text("\n\n".join(markers), size=17, color=p.text, selectable=True),
                    actions=[button(p, "Close", call(page.pop_dialog))],
                )
            )

    def recenter(self):
        self.view.tracking = True
        self.view.resume_after = None
        self.render()

    def fit_target(self):
        if self.owner.state.target:
            self.view.fit_circle(self.owner.state.target, self.w, self.h, until=self.owner.data.fixes)
            self.render()

    def zoom(self, amount):
        self.view.zoom = max(1, min(20, self.view.zoom + amount))
        self.render()

    async def scale_start(self, e):
        self.initial_zoom = self.view.zoom

    async def drag(self, e):
        movement = e.focal_point_delta
        if movement.x or movement.y:
            self.view.pan(movement.x, movement.y)
        if e.pointer_count >= 2:
            self.view.zoom = min(20, max(1, self.initial_zoom + round(math.log2(max(0.01, e.scale)))))
        self.render()

    async def scroll(self, e):
        self.zoom(1 if e.scroll_delta.y < 0 else -1)

    def _images(self, pen):
        w, h, p = self.w, self.h, self.owner.p
        old, self.images = self.images, {}
        cells = list(self.view.tiles(w, h))
        for key, left, top in cells:
            source = self.owner.tiles
            # At world zoom a screen may span the date line more than once.
            # Different wrapped copies need distinct Flet controls.
            wrapped = (key, int((left + TILE / 2) // (TILE * 2 ** key[0])))
            image = old.get(wrapped)
            if not image and source:
                content = source.get(*key)
                if content:
                    image = ft.Image(
                        src=content,
                        width=TILE,
                        height=TILE,
                        fit=ft.BoxFit.FILL,
                        error_content=ft.Container(bgcolor=p.raised),
                    )
            if image:
                self.images[wrapped] = image
                image.left, image.top = left, top
            else:
                pen.rect(left, top, TILE, TILE, p.bg)
                for i in range(0, TILE, 64):
                    pen.segment(left + i, top, left + i, top + TILE, p.line)
                    pen.segment(left, top + i, left + TILE, top + i, p.line)
        self.tiles.controls = list(self.images.values())
        return len(self.images) == len(cells)

    def render(self):
        p, w, h = self.owner.p, self.w, self.h
        gps = self.owner.data.trail
        pkt = self.owner.data.latest
        sats = pkt.fields.get("GPS_SATS") if pkt else None
        self.details.value = f"{sats or '—'} satellites"
        self.fit.visible = bool(self.owner.state.target)
        focus = self.owner.nav.selection
        last_fix = gps[-1] if gps else None
        self.view.follow(self.owner.data.fixes, (focus and focus.gps) or last_fix or self.owner.origin)
        pen = Pen()
        full = self._images(pen)
        self.credit.visible = bool(self.images and self.credit.content.value)
        mpp = resolution(self.view.center[0], self.view.zoom)
        if self.owner.state.target:
            target = self.owner.state.target
            x, y = self.view.local(target[:2], w, h)
            radius = min(target[2] / mpp, 2e7)
            pen.dot(x, y, radius, ft.Colors.with_opacity(0.14, p.amber))
            pen.dot(x, y, radius, p.amber, 2)
            pen.dot(x, y, 4, p.amber)
        if gps:
            path = [self.view.local(loc, w, h) for loc in gps]
            pen.curve(path, "#162739", 6)
            pen.curve(path, "#56E9D2", 3)
            pen.dot(*path[0], 5, "#FFD58A")
            pen.dot(*path[-1], 10, "#09222C")
            pen.dot(*path[-1], 6, "#56E9D2")
            if focus and focus.gps:
                pen.dot(*self.view.local(focus.gps, w, h), 9, p.amber, 3)
        pen.rect(10, 10, 173, 29, "#DF0B1925", 8)
        source = "Tiles" if full else ("Partial" if self.images else "Grid only")
        pen.word(21, 24, f"{source}   /   z{self.view.zoom}   /   N", "#F2F9FF", 13, bold=True)
        pen.arrow((168, 30), (168, 17), "#F2F9FF", 7)
        units = 10 ** math.floor(math.log10(mpp * 110))
        dist = max(units * x for x in (1, 2, 5) if units * x <= mpp * 110)
        bar = dist / mpp
        pen.rect(10, h - 79, bar + 24, 32, "#DF0B1925", 7)
        pen.segment(21, h - 54, 21 + bar, h - 54, "#D5EDF7", 2)
        pen.word(
            19 + bar / 2,
            h - 67,
            f"{dist:g} m" if dist < 1000 else f"{dist / 1000:g} km",
            "#F2F9FF",
            11,
            center=True,
        )
        inspected = focus.gps if focus else None
        shown = inspected or last_fix
        prefix = "Pinned · " if inspected else "Last · " if pkt and not pkt.gps else ""
        self.position.value = f"{prefix}{shown[0]:.6f}, {shown[1]:.6f}" if shown else "No GPS fix"
        self.graphics.shapes = pen.items
