"""Chart actions shared by desktop dashboards and offline replay."""

import csv
import io
import math
from html import escape

import flet as ft
import flet.canvas as cv

from .common import BOLD, button, call, label, number_pad, row


def chart_csv(graph, packets):
    """Keep the received time and counter next to the derived X coordinate."""
    stream = io.StringIO(newline="")
    writer = csv.writer(stream)
    writer.writerow(["MISSION_TIME", "PACKET_COUNT", "PLOT_SECONDS", "LATE", *graph.keys])
    for pkt in packets:
        writer.writerow(
            [
                pkt.fields["MISSION_TIME"],
                pkt.serial,
                pkt.timeline,
                int(pkt.delayed),
                *(pkt.values[key] for key in graph.keys),
            ]
        )
    return stream.getvalue().encode("utf-8")


def _paint(color, name="fill"):
    color, _, opacity = color.partition(",")
    alpha = float(opacity or 1)
    if len(color) == 9 and color.startswith("#"):
        alpha *= int(color[1:3], 16) / 255
        color = "#" + color[3:]
    return f'{name}="{escape(color)}" {name}-opacity="{alpha:g}"'


def chart_svg(graph, width, height, shapes, background):
    """Serialize the actual plot primitives, including independent Y axes."""
    title = escape(f"{graph.title}  {graph.unit}")
    out = [
        f'<svg xmlns="http://www.w3.org/2000/svg" width="{width}" height="{height}" viewBox="0 0 {width} {height}">',
        f"<title>{title}</title>",
        f'<rect width="100%" height="100%" {_paint(background)}/>',
        '<g stroke-linecap="round" stroke-linejoin="round" font-family="sans-serif">',
    ]
    for s in shapes:
        if isinstance(s, cv.Text):
            anchor = (
                "middle"
                if s.alignment == ft.Alignment.CENTER
                else ("end" if s.alignment == ft.Alignment.CENTER_RIGHT else "start")
            )
            weight = 700 if s.style.weight == BOLD else 500
            out.append(
                f'<text x="{s.x:g}" y="{s.y:g}" text-anchor="{anchor}" dominant-baseline="central" '
                f'font-weight="{weight}" font-size="{s.style.size:g}" {_paint(s.style.color)}>{escape(s.value)}</text>'
            )
            continue
        pen = s.paint
        style = (
            f'{_paint(pen.color, "stroke")} stroke-width="{pen.stroke_width:g}" fill="none"'
            if pen.style == ft.PaintingStyle.STROKE
            else _paint(pen.color)
        )
        if isinstance(s, cv.Points):
            coords = " ".join(f"{x:.3f},{y:.3f}" for x, y in s.points)
            out.append(f'<polyline points="{coords}" {style}/>')
        elif isinstance(s, cv.Line):
            out.append(f'<line x1="{s.x1:g}" y1="{s.y1:g}" x2="{s.x2:g}" y2="{s.y2:g}" {style}/>')
        elif isinstance(s, cv.Circle):
            out.append(f'<circle cx="{s.x:g}" cy="{s.y:g}" r="{s.radius:g}" {style}/>')
        elif isinstance(s, cv.Rect):
            out.append(f'<rect x="{s.x:g}" y="{s.y:g}" width="{s.width:g}" height="{s.height:g}" {style}/>')
        else:
            raise TypeError(f"Unsupported plot element: {type(s).__name__}")
    return "\n".join([*out, "</g></svg>"]).encode("utf-8")


def matplotlib_program(graph, packets, limits, scales):
    """A portable analysis file containing only constants and numeric samples."""
    lines = [
        "# Flightdesk chart. Run with Python and matplotlib installed.",
        "import matplotlib.pyplot as plt",
        "fig, left = plt.subplots(layout='constrained')",
        f"left.set_title({graph.title!r})",
        "left.set_xlabel('Display time (s)')",
        f"left.set_xlim({limits!r})",
        "left.grid(alpha=.25)",
        f"times = {[pkt.timeline for pkt in packets]!r}",
    ]
    if len(scales) > 1:
        lines.append("right = left.twinx()")
    for i, scale in enumerate(scales):
        side = "right" if i else "left"
        unit = graph.legends[i] if len(scales) > 1 else graph.unit
        lines.extend([f"{side}.set_ylabel({unit!r})", f"{side}.set_ylim({scale.low!r}, {scale.high!r})"])
    for i, key in enumerate(graph.keys):
        side = "right" if i and len(scales) > 1 else "left"
        values = [pkt.values[key] for pkt in packets]
        lines.append(f"{side}.plot(times, {values!r}, color='C{i}', label={key!r})")
    return ("\n".join([*lines, "fig.legend()", "plt.show()", ""])).encode("utf-8")


def validate_range(low, high, time_axis=False):
    if not (math.isfinite(low) and math.isfinite(high) and -1e22 <= low < high <= 1e22):
        raise ValueError("Enter a finite minimum smaller than the maximum.")
    if time_axis and (low < 0 or high - low < 0.001 or high > 1.1e10):
        raise ValueError("Time must start at 0 or later and span at least 0.001 s.")
    if high - low < 1e-10:
        raise ValueError("Select a wider range.")
    return low, high


def axes_dialog(plot):
    """Stage all edits locally and apply them together, or discard on cancel."""
    owner, chart = plot.owner, plot.graph
    p, page, nav = owner.p, owner.page, owner.nav
    fields, rows = [], []
    unit = chart.unit
    names = ["Time · s"] + (["Left · V", "Right · mA"] if plot.index == 1 else [f"Value · {unit}"])
    bounds = [plot.limits, *((s.low, s.high) for s in plot.scales)]
    auto = [plot.index not in nav.windows] + [
        ((plot.index, i) not in nav.axes) for i in range(len(plot.scales))
    ]
    error = label("", 14, p.danger, max_lines=2)

    def update(i):
        for tag, value in zip(fields[i][:2], bounds[i]):
            tag.content = f"{value:.9g}"
        fields[i][2].content = "Auto" if auto[i] else "Fixed"
        fields[i][2].color = p.accent if auto[i] else p.amber

    def adjust(i, factor, by):
        low, high = bounds[i]
        width = high - low
        mid = (high + low) / 2 + by * width
        new_low = mid - width * factor / 2
        if i == 0:
            new_low = max(0, new_low)
        bounds[i] = new_low, new_low + width * factor
        auto[i] = False
        update(i)

    def change(i, side):
        def replace(value):
            if value:
                pair = list(bounds[i])
                pair[side] = float(value)
                bounds[i] = tuple(pair)
                auto[i] = False
                update(i)

        number_pad(
            page,
            p,
            f"{bounds[i][side]:.12g}",
            names[i] + (" · Minimum" if not side else " · Maximum"),
            replace,
        )

    def toggle(i):
        auto[i] = not auto[i]
        update(i)

    def apply():
        try:
            for i, pair in enumerate(bounds):
                if not auto[i]:
                    validate_range(*pair, time_axis=not i)
        except ValueError as exc:
            error.value = str(exc)
            return
        nav.selection = None
        for i, pair in enumerate(bounds):
            table, key = (nav.axes, (plot.index, i - 1)) if i else (nav.windows, plot.index)
            if auto[i]:
                table.pop(key, None)
            else:
                table[key] = pair
        if auto[0]:
            nav.anchor = None
        page.pop_dialog()
        owner.paint()

    def all_points():
        nav.all_points(plot.data, plot.index)
        page.pop_dialog()
        owner.paint()

    for i, name in enumerate(names):
        a, b = [
            button(p, "0", call(change, i, j), expand=True, tip=f"{name} {end}")
            for j, end in enumerate(("minimum", "maximum"))
        ]
        mode = button(p, "Auto", call(toggle, i), width=85)
        fields.append((a, b, mode))
        update(i)
        moves = [
            button(p, "", call(adjust, i, f, d), width=46, icon=icon, tip=f"{name} {tip}")
            for f, d, icon, tip in (
                (1, -0.25, ft.Icons.ARROW_BACK if i == 0 else ft.Icons.ARROW_DOWNWARD, "decrease"),
                (2, 0, ft.Icons.REMOVE, "zoom out"),
                (0.5, 0, ft.Icons.ADD, "zoom in"),
                (1, 0.25, ft.Icons.ARROW_FORWARD if i == 0 else ft.Icons.ARROW_UPWARD, "increase"),
            )
        ]
        rows.extend(
            [row([label(name, 15, p.text, BOLD, expand=True), *moves], gap=4), row([a, b, mode], gap=5)]
        )
    dialog = ft.AlertDialog(
        title=label(f"{chart.title} · Axes", 20, p.text, BOLD),
        bgcolor=p.card,
        scrollable=True,
        inset_padding=12,
        content_padding=16,
        content=ft.Column(
            [
                ft.Text(
                    "Tap a minimum or maximum to enter a value. Auto time follows the linked charts.",
                    size=14,
                    color=p.quiet,
                ),
                *rows,
                error,
            ],
            tight=True,
            width=435,
            spacing=6,
        ),
        actions=[
            button(p, "View all", call(all_points)),
            button(p, "Cancel", call(page.pop_dialog)),
            button(p, "Apply", call(apply), kind="accent"),
        ],
    )
    page.show_dialog(dialog)
    return dialog


def export_dialog(plot):
    owner = plot.owner
    page, p = owner.page, owner.p
    packets, buffered = plot.visible, plot.data.packets
    graph = plot.graph
    limits, scales = plot.limits, plot.scales
    shapes = tuple(plot.canvas.shapes)
    title = graph.title.lower().replace(" ", "-")
    err = label("", 14, p.danger, max_lines=3)

    async def save(kind):
        try:
            if kind == "svg":
                data = chart_svg(graph, plot.w, plot.h, shapes, plot.background)
            elif kind == "png":
                data = await plot.image.capture(pixel_ratio=2)
                if not data or not data.startswith(b"\x89PNG"):
                    raise ValueError("No chart image was returned")
            elif kind in ("py", "open"):
                data = matplotlib_program(graph, packets, limits, scales)
                if kind == "open":
                    await owner.analysis(data)
                    page.pop_dialog()
                    return
            else:
                data = chart_csv(graph, buffered if kind == "all" else packets)
            name = f"{title}-buffer.csv" if kind == "all" else f"{title}.{kind}"
            await owner.saver.save_file(file_name=name, src_bytes=data)
            page.pop_dialog()
        except Exception as exc:  # noqa: BLE001 - surface native picker and client errors to the user
            err.value = f"Export failed: {exc}"

    def option(name, kind):
        async def tap(e):
            await save(kind)

        return button(p, name, tap, expand=True)

    rows = [
        label(f"{len(packets)} visible · {len(buffered)} retained", 15, p.quiet),
        row([option("Visible CSV", "csv"), option("Buffer CSV", "all")]),
        row([option("PNG", "png"), option("SVG", "svg")]),
        row([option("Matplotlib .py", "py")] + ([option("Open plot", "open")] if owner.analysis else [])),
        err,
    ]
    dialog = ft.AlertDialog(
        title=label(f"{graph.title} · Export", 20, p.text, BOLD),
        bgcolor=p.card,
        scrollable=True,
        content=ft.Column(rows, width=380, tight=True),
        actions=[button(p, "Close", call(page.pop_dialog))],
    )
    page.show_dialog(dialog)
    return dialog
