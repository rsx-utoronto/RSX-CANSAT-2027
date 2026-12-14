"""Shared visual language; use only built-in fonts and icons so field use is offline."""

import math
import re
import time
from dataclasses import dataclass, field, replace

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
    button_text: str | None = None
    input_text: str | None = None
    highlight: str | None = None
    highlight_text: str | None = None
    roles: dict = field(default_factory=dict)

    def role(self, section, key, fallback):
        return self.roles.get(section, {}).get(key, fallback)

    def trace(self, index):
        colors = self.role("graph", "pen_colors", (self.accent, self.blue, self.amber))
        return colors[min(index, len(colors) - 1)]


def _color(value):
    if isinstance(value, str):
        if re.fullmatch("#[0-9a-fA-F]{6}(?:[0-9a-fA-F]{2})?", value):
            return value
        named = {
            "black": "000000",
            "white": "FFFFFF",
            "w": "FFFFFF",
            "red": "FF0000",
            "green": "008000",
            "blue": "0000FF",
            "grey": "808080",
            "gray": "808080",
            "yellow": "FFFF00",
            "y": "FFFF00",
        }
        if value.lower() in named:
            return "#" + named[value.lower()]
        if value.startswith("rgba(") and value.endswith(")"):
            value = [int(k.strip()) for k in value[5:-1].split(",")]
    if (
        isinstance(value, list)
        and len(value) in (3, 4)
        and all(type(v) is int and 0 <= v <= 255 for v in value)
    ):
        return "#" + "".join(f"{v:02X}" for v in value[3:] + value[:3])
    raise ValueError(f"Invalid theme colour: {value}")


def _style_tokens(group, colors):
    result = {}
    for role, raw in colors.items():
        if group == "graph" and role == "pen_width":
            if not isinstance(raw, (int, float)) or not 0.25 <= raw <= 12:
                raise ValueError("Graph pen_width must be between 0.25 and 12")
            result[role] = raw
        elif group == "graph" and role == "pen_colors":
            if not isinstance(raw, list) or not raw:
                raise ValueError("Set at least one graph pen color")
            result[role] = tuple(_color(v) for v in raw)
        else:
            result[role] = _color(raw)
    return result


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
    def __init__(self, theme="night", overrides=None, *, summary=True, pulse=True):
        self.summary, self.pulse = summary, pulse
        self.name = theme
        self.palettes = dict(PALETTES)
        for name, colors in (overrides or {}).items():
            if name not in self.palettes:
                continue
            roles, tokens = {}, {}
            for key, color in colors.items():
                if key in ("logs", "status", "inputs", "graph", "visualization"):
                    roles[key] = _style_tokens(key, color)
                elif key in Palette.__annotations__ and key not in ("dark", "roles"):
                    tokens[key] = _color(color)
                else:
                    raise ValueError(f"Invalid theme setting: {name}.{key}")
            self.palettes[name] = replace(PALETTES[name], roles=roles, **tokens)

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

        async def option(e):
            setattr(self, e.control.data, e.control.value)
            repaint()

        choices.extend(
            [
                ft.Switch(
                    label=title, data=key, value=getattr(self, key), on_change=option, active_color=p.accent
                )
                for key, title in (("summary", "Telemetry strip"), ("pulse", "Pulse current phase"))
            ]
        )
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
        "normal": (p.raised, p.button_text or p.text),
        "accent": (p.highlight or p.accent, p.highlight_text or p.bg),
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


def input_border(p):
    return {
        ft.ControlState.DEFAULT: ft.OutlineInputBorder(
            side=ft.BorderSide(color=p.role("inputs", "border", p.line)), border_radius=10
        ),
        ft.ControlState.FOCUSED: ft.OutlineInputBorder(
            side=ft.BorderSide(width=2, color=p.role("inputs", "focus_border", p.accent)), border_radius=10
        ),
    }


def input_colors(p):
    return {
        "color": p.input_text or p.text,
        "bgcolor": p.role("inputs", "background", None),
        "focused_bgcolor": p.role("inputs", "focus_background", None),
        "border": input_border(p),
    }


def number_pad(page, p, initial, title, accept):
    field = ft.TextField(
        value=initial,
        **input_colors(p),
        label=title,
        text_size=21,
        keyboard_type=ft.KeyboardType.NUMBER,
        dense=True,
        height=52,
    )

    def press(char):
        field.error = None
        result = field.value or ""
        if char == "Clear":
            result = ""
        elif char == "Back":
            result = result[:-1]
        elif char == "±":
            result = result[1:] if result.startswith("-") else "-" + result
        elif char != "." or "." not in result:
            result += char
        field.value = result[:20]

    def apply():
        value = (field.value or "").strip()
        try:
            if value and not math.isfinite(float(value)):
                raise ValueError()
        except ValueError:
            field.error = "Enter a finite number"
            return
        accept(value)
        page.pop_dialog()

    keys = [
        row([button(p, char, call(press, char), expand=True) for char in line], gap=6)
        for line in (
            ("7", "8", "9", "Back"),
            ("4", "5", "6", "Clear"),
            ("1", "2", "3", "±"),
            ("0", "."),
        )
    ]
    dialog = ft.AlertDialog(
        bgcolor=p.card,
        scrollable=True,
        inset_padding=12,
        content_padding=16,
        content=ft.Column([field, *keys], tight=True, width=332, spacing=5),
        actions=[
            button(p, "Cancel", call(page.pop_dialog)),
            button(p, "Apply", call(apply), kind="accent"),
        ],
    )
    page.show_dialog(dialog)
    return dialog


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
        self.count = label("", 16, p.role("status", "label_text", p.text))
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
        self.cameras.color = (
            self.p.role("status", "green", self.p.accent)
            if any(state.status.cameras)
            else self.p.role("status", "init", self.p.quiet)
        )
        self.source.color = (
            self.p.role("status", "green", self.p.accent)
            if tag == "LIVE"
            else self.p.role("status", "blue", self.p.amber)
        )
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
        self.status.color = (
            self.p.role("status", "red", self.p.danger)
            if warn
            else self.p.role("status", "green", self.p.accent)
        )
