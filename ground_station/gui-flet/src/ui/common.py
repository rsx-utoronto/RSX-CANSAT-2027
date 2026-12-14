"""Shared visual language; use only built-in fonts and icons so field use is offline."""

import re
import time
from dataclasses import dataclass, replace

import flet as ft

from flight.telemetry import hms

BOLD = ft.FontWeight.W_700
MEDIUM = ft.FontWeight.W_500
CENTER = ft.Alignment.CENTER
ELLIPSIS = ft.TextOverflow.ELLIPSIS


@dataclass(frozen=True)
class Palette:
    bg: str
    card: str
    raised: str
    line: str
    text: str
    quiet: str
    accent: str
    blue: str
    amber: str
    danger: str
    selected: str
    dark: bool


PALETTES = {
    "night": Palette(
        "#0A1420",
        "#142435",
        "#21384B",
        "#314759",
        "#EFF6FB",
        "#ABC0D2",
        "#69E4CB",
        "#85B9FF",
        "#FFD37E",
        "#FFA6AD",
        "#1B4549",
        True,
    ),
    "day": Palette(
        "#E7EFF3",
        "#FFFFFF",
        "#E6EFF6",
        "#D1DFE7",
        "#122638",
        "#496379",
        "#006D62",
        "#2058B0",
        "#985309",
        "#AC2134",
        "#D6F3EB",
        False,
    ),
    "high_contrast": Palette(
        "#E1E1E1",
        "#FFFFFF",
        "#E9E9E9",
        "#343434",
        "#000000",
        "#222222",
        "#005234",
        "#0026A6",
        "#7F3F00",
        "#9C001D",
        "#CEF8DF",
        False,
    ),
    "black_high_contrast": Palette(
        "#000000",
        "#080808",
        "#1C1C1C",
        "#B5B5B5",
        "#FFFFFF",
        "#EBEBEB",
        "#41FFAE",
        "#77CDFF",
        "#FFFF00",
        "#FF8585",
        "#113C2F",
        True,
    ),
}


class Appearance:
    def __init__(self, theme="night", overrides=None):
        self.name = theme
        self.palettes = dict(PALETTES)
        for name, colors in (overrides or {}).items():
            if name not in self.palettes:
                continue
            for key, color in colors.items():
                if (
                    key not in Palette.__annotations__
                    or key == "dark"
                    or not re.fullmatch("#[0-9a-fA-F]{6}", color)
                ):
                    raise ValueError(f"Invalid theme setting: {name}.{key}")
            self.palettes[name] = replace(PALETTES[name], **colors)

    @property
    def colors(self):
        return self.palettes[self.name]

    def style(self, page):
        p = self.colors
        page.bgcolor = p.bg
        page.theme = ft.Theme(color_scheme_seed=p.accent)
        page.dark_theme = ft.Theme(color_scheme_seed=p.accent)
        page.theme_mode = ft.ThemeMode.DARK if p.dark else ft.ThemeMode.LIGHT

    def choose(self, page, repaint):
        p = self.colors

        def select(key):
            self.name = key
            page.pop_dialog()
            repaint()

        async def fullscreen(e):
            page.window.full_screen = not page.window.full_screen
            page.pop_dialog()

        async def close(e):
            await page.window.close()

        choices = [
            button(
                p,
                key.replace("_", " ").title(),
                call(select, key),
                icon=ft.Icons.CHECK if self.name == key else ft.Icons.CONTRAST,
                kind="accent" if self.name == key else "normal",
            )
            for key in self.palettes
        ]
        if not page.web and not page.pyodide:
            choices.extend(
                [
                    button(p, "Toggle fullscreen", fullscreen, icon=ft.Icons.FULLSCREEN),
                    button(p, "Close window", close, icon=ft.Icons.CLOSE),
                ]
            )
        page.show_dialog(
            ft.AlertDialog(
                title=label("Display settings", 22, p.text, BOLD),
                bgcolor=p.card,
                scrollable=True,
                content=ft.Column(
                    choices, tight=True, width=290, horizontal_alignment=ft.CrossAxisAlignment.STRETCH
                ),
                actions=[button(p, "Done", call(page.pop_dialog))],
            )
        )


def call(func, *args):
    """Keep callbacks that mutate controls on the Flet event loop."""

    async def perform(_):
        func(*args)

    return perform


def label(value, size, color, weight=MEDIUM, **opts):
    opts.setdefault("max_lines", 1)
    opts.setdefault("overflow", ELLIPSIS)
    return ft.Text(value, color=color, size=size, weight=weight, **opts)


def button(
    p,
    text,
    handler,
    *,
    icon=None,
    kind="normal",
    width=None,
    expand=False,
    height=48,
    tip=None,
    size=15,
    disabled=False,
):
    bg, fg = {
        "normal": (p.raised, p.text),
        "accent": (p.accent, p.bg),
        "tint": (p.selected, p.accent),
        "danger": (ft.Colors.with_opacity(0.14, p.danger), p.danger),
        "plain": (p.card, p.quiet),
    }[kind]
    content = text or None
    if icon is not None and not text:
        content = ft.Icon(icon, color=fg, semantics_label=tip)
        icon = None
    return ft.Button(
        content=content,
        icon=icon,
        tooltip=tip,
        disabled=disabled,
        color=fg,
        bgcolor=bg,
        icon_color=fg,
        elevation=0,
        on_click=handler,
        width=width,
        height=height,
        expand=expand,
        style=ft.ButtonStyle(
            shape=ft.RoundedRectangleBorder(radius=10),
            text_style=ft.TextStyle(size=size, weight=ft.FontWeight.W_600),
            padding=ft.Padding.symmetric(horizontal=12 if text else 0),
        ),
    )


def row(items, *, gap=10, **kwargs):
    return ft.Row(items, spacing=gap, vertical_alignment=ft.CrossAxisAlignment.CENTER, **kwargs)


def box(p, item, w=None, h=None, pad=None, **opts):
    return ft.Container(
        item,
        width=w,
        height=h,
        padding=pad,
        bgcolor=p.card,
        border_radius=15,
        clip_behavior=ft.ClipBehavior.HARD_EDGE,
        **opts,
    )


def value_text(value, decimals=1):
    return "—" if value is None else f"{value:.{decimals}f}"


class Header:
    def __init__(self, page, appearance, title, width, repaint):
        p = appearance.colors
        self.p = p
        self.height = 68 if width >= 950 else 58
        self.short = width < 650
        self.source = label("", 12 if self.short else 14, p.amber, BOLD)
        self.badge = ft.Container(
            self.source,
            padding=ft.Padding.symmetric(horizontal=8 if self.short else 14, vertical=9),
            border_radius=9,
            bgcolor=ft.Colors.with_opacity(0.12, p.amber),
        )
        self.phase = label("", 18, p.accent, BOLD, expand=True)
        self.control_mode = label("", 15, p.quiet, BOLD)
        self.cameras = label("", 15, p.quiet)
        self.clock = label("", 22 if width >= 950 else 17, p.text, BOLD)
        self.count = label("", 16, p.text)
        self.freshness = label("", 15, p.quiet)
        self.status = ft.Icon(ft.Icons.FIBER_MANUAL_RECORD, size=13, color=p.quiet)
        icon = ft.Icon(ft.Icons.FLIGHT, size=30, color=p.accent, rotate=0.5)
        pieces = []
        if width >= 600:
            pieces.extend([icon, label("RSX", 23, p.text, ft.FontWeight.W_800)])
        if width >= 1100:
            pieces += [
                ft.VerticalDivider(color=p.line, width=12, leading_indent=16, trailing_indent=16),
                label(title, 19, p.text, BOLD),
            ]
        if width >= 350:
            pieces.append(self.badge)
        pieces.append(self.phase)
        if width >= 1320:
            pieces.append(self.control_mode)
        if width >= 1470:
            pieces.append(self.cameras)
        pieces.append(self.clock)
        if width >= 805:
            pieces += [
                ft.VerticalDivider(color=p.line, width=12, leading_indent=16, trailing_indent=16),
                self.count,
            ]
        if width >= 660:
            pieces.append(row([self.status, self.freshness], gap=6))
        pieces.append(
            button(
                p,
                "Display" if width >= 1130 else "",
                call(appearance.choose, page, repaint),
                icon=ft.Icons.TUNE,
                width=None if width >= 1130 else 48,
                tip="Display settings",
            )
        )
        self.control = ft.Container(
            row(pieces, gap=18 if width >= 1120 else 9),
            bgcolor=p.card,
            height=self.height,
            padding=ft.Padding.symmetric(horizontal=16 if width > 600 else 8),
        )

    def show(self, state, threshold):
        pkt = state.flight.latest
        phase = state.status.phase
        self.phase.value = phase.replace("_", " ") if phase != "UNKNOWN" else "Standby"
        self.phase.color = self.p.accent
        name = state.connection
        tag = (
            "REPLAY"
            if state.replay
            else (
                "SIMULATOR"
                if name == "SIM"
                else ("OFFLINE" if not name else ("RADIO · SIM" if state.status.mode == "S" else "LIVE"))
            )
        )
        self.source.value = (
            {"SIMULATOR": "SIM", "OFFLINE": "OFF", "REPLAY": "FILE", "RADIO · SIM": "S MODE"}.get(tag, tag)
            if self.short
            else tag
        )
        mode = {"S": "Simulation", "F": "Flight"}.get(state.status.mode, "")
        ctrl = {"AUTONOMOUS": "Auto", "MANUAL": "Manual"}.get(state.status.control, "")
        self.control_mode.value = "   /   ".join(
            filter(None, (mode, ctrl, "Forwarding" if state.forwarding else ""))
        )
        self.control_mode.color = self.p.amber if ctrl == "Manual" else self.p.quiet
        self.cameras.value = "     ".join(
            f"CAM {i}  {'On' if v else 'Off'}"
            for i, v in enumerate(state.status.cameras, 1)
            if v is not None
        )
        self.cameras.color = self.p.accent if any(state.status.cameras) else self.p.quiet
        self.source.color = self.p.accent if tag == "LIVE" else self.p.amber
        self.badge.bgcolor = ft.Colors.with_opacity(0.12, self.source.color)
        self.badge.tooltip = name or "No port open"
        self.count.value = f"{state.flight.count} / {pkt.serial if pkt else '—'} packets"
        self.clock.value = "T+ " + (hms(pkt.seconds) if pkt else "--:--:--")
        health, warn = state.signal(time.monotonic(), threshold)
        if health.startswith("Stale"):
            self.phase.value = f"{health.upper()}   /   {self.phase.value}"
            self.phase.color = self.p.danger
        if state.recording_error:
            health, warn = "File error", True
            if self.short:
                self.phase.value = "File error"
                self.phase.color = self.p.danger
        self.freshness.value = health
        self.freshness.tooltip = state.recording_error or health
        self.freshness.color = self.p.danger if warn else self.p.quiet
        self.status.color = self.p.danger if warn else self.p.accent
