"""Native preflight tile selector. No network until an explicit download."""

import asyncio
import threading
from dataclasses import dataclass
from pathlib import Path

import flet as ft
import flet.canvas as cv

from desktop.launch import native_backend
from desktop.tile_source import FORMATS, MAX_TILES, coverage, download, tile_url, url_list
from flight.demo import CENTER
from flight.geo import MAX_LAT, TILE, DirectoryTiles, Viewport, inverse, project
from ui.common import BOLD, PALETTES, button, call, label, row
from ui.draw import Pen


@dataclass(frozen=True)
class MapOptions:
    directory: Path
    center: tuple = CENTER
    bounds: tuple | None = None
    zooms: tuple = (12, 17)
    interval: float = 0.5
    template: str = ""
    credit: str = ""
    format: str = "simple"


def default_bounds(center=CENTER):
    lat, lon = center
    return lat - 0.004, lon - 0.006, lat + 0.004, lon + 0.006


class TilePlanner:
    def __init__(self, page, args):
        self.page = page
        self.root = args.directory.resolve()
        self.interval = args.interval
        self.cache = DirectoryTiles(self.root)
        self.default_box = default_bounds(getattr(args, "center", CENTER))
        self.view = Viewport(CENTER, 15)
        self.origin = None
        self.cancel = threading.Event()
        self.busy = False
        self.p = p = PALETTES["night"]
        page.title = "Flightdesk · Offline maps"
        page.bgcolor = p.bg
        page.theme_mode = ft.ThemeMode.DARK
        self.picker = ft.FilePicker()
        page.services.append(self.picker)
        self.images = ft.Stack()
        self.canvas = cv.Canvas()
        self.map = ft.Stack(
            [
                self.images,
                ft.GestureDetector(
                    content=self.canvas,
                    on_pan_start=self.begin,
                    on_pan_update=self.move,
                    on_pan_end=self.finish,
                    on_scroll=self.wheel,
                    drag_interval=30,
                ),
            ],
            clip_behavior=ft.ClipBehavior.HARD_EDGE,
        )
        self.toggle = button(p, "Select area", call(self.toggle_mode), kind="accent", expand=True)
        self.selecting = True

        def edit(name, value):
            return ft.TextField(
                label=name,
                value=str(value),
                expand=True,
                dense=True,
                on_change=self.manual,
                keyboard_type=ft.KeyboardType.NUMBER,
            )

        self.coords = [
            edit(name, f"{v:.7f}")
            for name, v in zip(("South", "West", "North", "East"), args.bounds or self.default_box)
        ]
        self.lo, self.hi = [
            edit(name, value)
            for name, value in zip(
                ("Min zoom", "Max zoom"), args.zooms if args.zooms != (1, 20) else (12, 17)
            )
        ]
        self.source = ft.TextField(
            label="Authorized XYZ template",
            hint_text="https://…/{z}/{x}/{y}.png",
            value=args.template or "",
            dense=True,
        )
        self.credit = ft.TextField(
            label="Attribution", value=args.credit or self.cache.attribution, dense=True
        )
        self.count = label("", 16, p.accent, BOLD, max_lines=3)
        self.place = label("", 13, p.quiet)
        self.status = ft.Text("", size=14, color=p.quiet, selectable=True)
        self.progress = ft.ProgressBar(value=0, color=p.accent)
        self.action = button(p, "Download missing tiles", self.confirm, icon=ft.Icons.DOWNLOAD, kind="tint")
        self.stop = button(p, "Cancel download", call(self.cancel.set), kind="danger")
        self.stop.visible = False
        self.format = ft.Dropdown(
            label="List format",
            value=getattr(args, "format", "simple"),
            options=[ft.DropdownOption(key=k, text=v) for k, v in FORMATS.items()],
            expand=True,
            height=54,
        )
        self.options = ft.ListView(
            spacing=11,
            padding=12,
            controls=[
                label("Coverage", 20, p.text, BOLD),
                row(self.coords[:2]),
                row(self.coords[2:]),
                row([self.lo, self.hi]),
                row(
                    [self.toggle, button(p, "Fit", call(self.fit)), button(p, "Reset", call(self.reset))],
                    gap=6,
                ),
                self.count,
                ft.Text(
                    "Drag to mark a rectangle. Switch to pan to move the grid. Preview uses your local cache only.",
                    color=p.quiet,
                    size=13,
                ),
                self.source,
                self.credit,
                row([self.format, button(p, "Save list", self.export, icon=ft.Icons.SAVE_ALT)], gap=6),
                self.action,
                self.stop,
                self.progress,
                self.status,
                ft.Text(str(self.root), size=13, color=p.quiet, selectable=True),
            ],
        )
        self.title = row(
            [
                label("Offline maps", 20, p.text, BOLD, expand=True),
                self.place,
                button(p, "", call(self.zoom, -1), width=48, icon=ft.Icons.REMOVE, tip="Zoom out"),
                button(p, "", call(self.zoom, 1), width=48, icon=ft.Icons.ADD, tip="Zoom in"),
            ]
        )
        self.panel = ft.Container(self.options, bgcolor=p.card, border_radius=14)
        self.body = ft.Column(spacing=10, expand=True)
        self.layout()
        self.fit()
        page.add(self.body)
        page.on_resize = self.resize
        page.on_close = self.close

    @property
    def bounds(self):
        return tuple(float(f.value) for f in self.coords)

    @property
    def zooms(self):
        return int(self.lo.value), int(self.hi.value)

    def layout(self):
        width = max(314, int(self.page.width or 1200) - 24)
        height = max(345, int(self.page.height or 780) - 84)
        narrow = width < 750
        w = width if narrow else width - 368
        h = max(235, height // 2) if narrow else height
        self.w, self.h = w, h
        for ctrl in (self.images, self.map, self.canvas):
            ctrl.width, ctrl.height = w, h
        self.panel.width = width if narrow else 358
        self.panel.height = max(215, height - h - 10) if narrow else height
        if narrow:
            inner = ft.Column([self.map, self.panel], spacing=10, expand=True, scroll=ft.ScrollMode.AUTO)
        else:
            inner = row([self.map, self.panel], gap=10)
        self.body.controls = [self.title, inner]

    async def close(self, e):
        self.cancel.set()

    async def resize(self, e):
        self.layout()
        self.redraw()

    def set_bounds(self, bounds):
        for f, value in zip(self.coords, bounds):
            f.value = f"{value:.7f}"

    def reset(self):
        self.set_bounds(self.default_box)
        self.fit()

    def fit(self):
        try:
            coverage(self.bounds, self.zooms)
        except ValueError:
            self.redraw()
            return
        south, west, north, east = self.bounds
        for z in range(20, 0, -1):
            x1, y1 = project((north, west), z)
            x2, y2 = project((south, east), z)
            if x2 - x1 < self.w * 0.8 and y2 - y1 < self.h * 0.8:
                break
        self.view = Viewport(inverse((x1 + x2) / 2, (y1 + y2) / 2, z), z)
        self.redraw()

    def toggle_mode(self):
        self.selecting = not self.selecting
        self.toggle.content = "Select area" if self.selecting else "Pan map"

    def zoom(self, delta):
        self.view.zoom = min(20, max(1, self.view.zoom + delta))
        self.redraw()

    async def wheel(self, e):
        self.zoom(1 if e.scroll_delta.y < 0 else -1)

    def geo(self, point):
        cx, cy = project(self.view.center, self.view.zoom)
        lat, lon = inverse(cx + point.x - self.w / 2, cy + point.y - self.h / 2, self.view.zoom)
        return min(MAX_LAT, max(-MAX_LAT, lat)), lon

    async def manual(self, e):
        self.redraw()

    async def begin(self, e):
        self.origin = self.geo(e.local_position) if e.local_position else None

    async def move(self, e):
        if not self.selecting:
            if e.local_delta:
                self.view.pan(e.local_delta.x, e.local_delta.y)
        elif self.origin and e.local_position:
            a, b = self.origin
            c, d = self.geo(e.local_position)
            self.set_bounds((min(a, c), min(b, d), max(a, c), max(b, d)))
        self.redraw()

    async def finish(self, e):
        self.origin = None

    def redraw(self):
        p, v = self.p, self.view
        pen = Pen()
        images = []
        for key, x, y in v.tiles(self.w, self.h):
            if tile := self.cache.get(*key):
                images.append(
                    ft.Image(src=tile, left=x, top=y, width=TILE, height=TILE, fit=ft.BoxFit.FILL)
                )
            else:
                pen.rect(x, y, TILE, TILE, p.card)
            pen.segment(x, y, x + TILE, y, p.line)
            pen.segment(x, y, x, y + TILE, p.line)
            lat, lon = inverse(key[1] * TILE, key[2] * TILE, v.zoom)
            pen.word(x + 8, y + 16, f"{lat:.5f} / {lon:.5f}", p.quiet, 13)
        self.images.controls = images
        self.place.value = (
            f"z{v.zoom}   /   {v.center[0]:.5f}, {v.center[1]:.5f}" if self.w > 530 else f"z{v.zoom}"
        )
        try:
            _, n = coverage(self.bounds, self.zooms)
            s, w, north, e = self.bounds
            x, y = v.local((north, w), self.w, self.h)
            right, bottom = v.local((s, e), self.w, self.h)
            pen.rect(x, y, abs(right - x), abs(bottom - y), ft.Colors.with_opacity(0.18, p.accent))
            pen.curve([(x, y), (x, bottom), (right, bottom), (right, y), (x, y)], p.accent, 2.5)
            for point in ((x, y), (right, bottom)):
                pen.dot(*point, 6, p.accent)
            self.count.color = p.accent if n <= MAX_TILES else p.amber
            self.count.value = f"{n:,} tiles · ~{n * 30 / 1024:.1f} MiB at 30 KiB/tile"
            if n > MAX_TILES:
                self.count.value += " · reduce coverage"
        except ValueError:
            self.count.value = "Enter valid bounds and zooms (1–20)"
            self.count.color = p.amber
        if self.cache.attribution:
            pen.rect(0, self.h - 32, self.w, 32, "#DB0C1822")
            pen.word(10, self.h - 16, self.cache.attribution, "#FFFFFF", 12)
        self.canvas.shapes = pen.items

    async def export(self, e):
        try:
            kind = self.format.value
            data = url_list(self.source.value, self.bounds, self.zooms, kind)
            total = coverage(self.bounds, self.zooms)[1]
            name = "idm-queue.cmd.txt" if kind == "idm_cmd" else "tile-urls.txt"
            path = await self.picker.save_file(file_name=name, src_bytes=data)
            if path:
                self.status.value = f"Saved {total} URLs"
        except (OSError, ValueError, RuntimeError) as exc:
            self.status.value = str(exc)

    async def confirm(self, e):
        try:
            _, total = coverage(self.bounds, self.zooms)
            template = self.source.value
            tile_url(template, (0, 0, 0))
            if total > MAX_TILES or not self.credit.value.strip():
                raise ValueError("Reduce coverage to 50,000 tiles and supply provider attribution.")
        except ValueError as exc:
            self.status.value = str(exc)
            return
        params = (self.root, template, self.bounds, self.zooms, self.credit.value)

        async def start(e):
            self.page.pop_dialog()
            await self.run_download(params)

        self.page.show_dialog(
            ft.AlertDialog(
                title=ft.Text("Prepare offline imagery?"),
                content=ft.Text(
                    f"Up to {total:,} tiles · existing files are kept. Confirm your provider permits offline caching.\n{self.root}"
                ),
                actions=[
                    button(self.p, "Cancel", call(self.page.pop_dialog)),
                    button(self.p, "Download", start, kind="accent"),
                ],
            )
        )

    async def run_download(self, params):
        if self.busy:
            return
        self.cancel.clear()
        self.busy = True
        self.action.visible = False
        self.stop.visible = True
        self.status.value = "Preparing…"
        self.progress.value = 0
        self.page.update()
        loop = asyncio.get_running_loop()

        def display(done, total, stats):
            self.progress.value = done / total
            self.status.value = f"{done}/{total} · {stats['saved']} saved · {stats['cached']} cached · {stats['unavailable']} missing"
            self.page.update()

        def progress(done, total, stats):
            if done in (1, total) or done % 25 == 0 or done == stats["saved"]:
                loop.call_soon_threadsafe(display, done, total, stats)

        try:
            await asyncio.to_thread(
                download, *params, interval=self.interval, progress=progress, stop=self.cancel
            )
            if self.cancel.is_set():
                self.status.value = "Cancelled · existing tiles retained"
        except (ValueError, OSError) as exc:
            self.status.value = f"Stopped: {exc}"
        finally:
            self.action.visible = True
            self.stop.visible = False
            self.busy = False
            self.cache = DirectoryTiles(self.root)
            self.redraw()


def run(args):
    if args.directory.is_file() or args.directory.suffix.lower() == ".zip":
        raise ValueError("Select a cache directory with --tiles or supply one to tools/tiles.py")

    async def build(page):
        if page.web:
            raise RuntimeError("Use this tool from the desktop")
        TilePlanner(page, args)

    with native_backend():
        ft.run(build, view=ft.AppView.FLET_APP, assets_dir=None)
