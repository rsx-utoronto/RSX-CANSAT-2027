"""In-memory file import and playback controls. No uploads or native dependencies."""

import asyncio
import time
import zipfile
from pathlib import Path

import flet as ft

from flight.demo import example_flight
from flight.geo import ArchiveTiles
from flight.telemetry import hms

from .common import BOLD, button, call, label, row


class Review:
    def __init__(self, owner, player):
        self.owner, self.player = owner, player
        self.mark = time.monotonic()
        self.sliding = False
        self.csv_picker = ft.FilePicker(on_result=self.pick_csv)
        self.tile_picker = ft.FilePicker(on_result=self.pick_tiles)
        owner.page.services.extend([self.csv_picker, self.tile_picker])

    def build(self, width):
        p = self.owner.p
        self.play = button(
            p, "", call(self.toggle), icon=ft.Icons.PLAY_ARROW, width=48, kind="accent", tip="Play or pause"
        )
        self.rate = button(p, "", call(self.faster), width=65, tip="Playback speed")
        self.caption = label(self.player.label, 15, p.text, BOLD, expand=True)
        self.clock = label("", 14, p.quiet, BOLD)
        self.slider = ft.Slider(
            min=self.player.start,
            max=max(self.player.start + 0.01, self.player.finish),
            value=self.player.position,
            expand=True,
            active_color=p.accent,
            on_change_start=self.grab,
            on_change=self.seek,
            on_change_end=self.release,
        )
        controls = [
            button(p, "", call(self.restart), width=48, icon=ft.Icons.REPLAY, tip="Restart replay"),
            button(
                p, "", call(self.step, -1), icon=ft.Icons.SKIP_PREVIOUS, width=48, tip="Previous packet"
            ),
            self.play,
            button(p, "", call(self.step, 1), icon=ft.Icons.SKIP_NEXT, width=48, tip="Next packet"),
            button(p, "−5 s", call(self.skip, -5)),
            button(p, "+5 s", call(self.skip, 5)),
            self.rate,
        ]
        source = [
            button(p, "Open CSV", None, icon=ft.Icons.FOLDER_OPEN, kind="tint"),
            button(p, "Demo", call(self.demo)),
            button(p, "Tiles ZIP", None),
        ]
        # File selection must begin inside the original user gesture on mobile browsers.
        for control, service, extensions in [
            (source[0], self.csv_picker, ["csv", "txt"]),
            (source[2], self.tile_picker, ["zip"]),
        ]:
            control.action = ft.PickFiles(
                service,
                file_type=ft.FilePickerFileType.CUSTOM,
                allowed_extensions=extensions,
                with_data=True,
            )
        self.height = 66 if width > 1080 else (114 if width >= 635 else 170)
        if width > 1080:
            items = [row([*source, self.caption, *controls, self.slider, self.clock])]
        elif width >= 635:
            items = [row([*source, self.caption]), row([*controls, self.slider, self.clock])]
        else:
            items = [
                row([*source, self.caption], gap=5),
                row(controls, gap=5, scroll=ft.ScrollMode.AUTO),
                row([self.slider, self.clock]),
            ]
        self.update()
        return ft.Container(
            ft.Column(items, spacing=5),
            bgcolor=p.card,
            height=self.height,
            padding=ft.Padding.symmetric(horizontal=10, vertical=6),
        )

    def update(self):
        self.play.content.icon = ft.Icons.PAUSE if self.player.running else ft.Icons.PLAY_ARROW
        summary = self.player.report.summary()
        self.caption.value = self.player.label + (" · " + summary if summary else "")
        self.caption.tooltip = self.caption.value + " " + self.player.report.first_issue
        self.caption.color = self.owner.p.amber if summary else self.owner.p.text
        self.clock.value = f"{hms(self.player.position - self.player.start)} / {hms(self.player.finish - self.player.start)}"
        self.rate.content = f"{self.player.rate:g}×"
        if not self.sliding:
            self.slider.value = self.player.position

    def tick(self):
        now = time.monotonic()
        self.player.elapse(now - self.mark)
        self.mark = now

    def toggle(self):
        self.mark = time.monotonic()
        if self.player.position >= self.player.finish:
            self.owner.nav.unpin()
        self.player.toggle()
        self.update()

    def faster(self):
        speeds = (0.25, 0.5, 1, 2, 4, 8)
        self.player.rate = speeds[(speeds.index(self.player.rate) + 1) % len(speeds)]
        self.update()

    def step(self, by):
        self.player.step(by)
        self.owner.nav.unpin()
        self.owner.refresh(True)

    def skip(self, seconds):
        self.player.seek(self.player.position + seconds)
        self.owner.nav.unpin()
        self.owner.refresh(True)

    def restart(self):
        self.player.seek(self.player.start)
        self.owner.nav.unpin()
        self.owner.refresh(True)

    async def grab(self, e):
        self.player.running = False
        self.sliding = True

    async def seek(self, e):
        self.player.seek(float(e.control.value))
        self.owner.nav.unpin()
        self.owner.refresh(True)

    async def release(self, e):
        self.sliding = False
        await self.seek(e)

    def demo(self):
        self.sliding = False
        self.player.load(example_flight(), "Demo")
        self.player.seek(38)
        self.owner.show_new_flight()

    async def pick_csv(self, e):
        await self.pick(False, e.files)

    async def pick_tiles(self, e):
        await self.pick(True, e.files)

    async def pick(self, tiles, files):
        self.player.running = False
        self.sliding = False
        try:
            if not files:
                return
            file = files[0]
            data = file.bytes
            if data is None and file.path and not self.owner.page.web:
                data = await asyncio.to_thread(Path(file.path).read_bytes)
            if not data:
                raise ValueError("The selected file is empty")
            if tiles:
                self.owner.tiles = ArchiveTiles(data)
                self.owner.rebuild()
            else:
                self.player.load_csv(data.decode("utf-8-sig"), file.name)
                self.owner.show_new_flight()
                if note := self.player.report.first_issue:
                    self.owner.page.show_dialog(
                        ft.AlertDialog(
                            title=ft.Text("Recording opened with warnings"),
                            content=ft.Text(f"{self.player.report.summary()}\n{note}"),
                            actions=[ft.TextButton("OK", on_click=call(self.owner.page.pop_dialog))],
                        )
                    )
        except (ValueError, OSError, RuntimeError, zipfile.BadZipFile) as exc:
            self.owner.page.show_dialog(
                ft.AlertDialog(
                    title=ft.Text("Unable to open file"),
                    content=ft.Text(str(exc)),
                    actions=[ft.TextButton("OK", on_click=call(self.owner.page.pop_dialog))],
                )
            )
