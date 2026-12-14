"""Small vector primitives; all dimensions are in Flutter logical pixels."""

import math

import flet as ft
import flet.canvas as cv


def ink(color, width=0):
    return ft.Paint(
        color=color,
        stroke_width=width,
        stroke_cap=ft.StrokeCap.ROUND,
        style=ft.PaintingStyle.STROKE if width else ft.PaintingStyle.FILL,
    )


class Pen:
    def __init__(self):
        self.items = []

    def segment(self, x, y, xx, yy, color, width=1):
        self.items.append(cv.Line(x, y, xx, yy, ink(color, width)))

    def curve(self, coords, color, width=2):
        if len(coords) > 1:
            self.items.append(cv.Points(coords, cv.PointMode.POLYGON, ink(color, width)))
        elif coords:
            self.dot(*coords[0], width, color)

    def dot(self, x, y, r, color, width=0):
        self.items.append(cv.Circle(x, y, r, ink(color, width)))

    def rect(self, x, y, w, h, color, r=0):
        self.items.append(cv.Rect(x, y, w, h, r, ink(color)))

    def word(self, x, y, text, color, size=14, *, center=False, right=False, bold=False):
        anchor = (
            ft.Alignment.CENTER
            if center
            else (ft.Alignment.CENTER_RIGHT if right else ft.Alignment.CENTER_LEFT)
        )
        style = ft.TextStyle(
            size=size, color=color, weight=ft.FontWeight.W_700 if bold else ft.FontWeight.W_500
        )
        self.items.append(cv.Text(x, y, str(text), style=style, alignment=anchor))

    def polygon(self, coords, color):
        path = [cv.Path.MoveTo(*coords[0]), *(cv.Path.LineTo(*p) for p in coords[1:]), cv.Path.Close()]
        self.items.append(cv.Path(path, ink(color)))

    def arrow(self, a, b, color, size=10):
        x, y = b
        self.segment(*a, x, y, color, 3)
        direction = math.atan2(y - a[1], x - a[0])
        self.polygon(
            [
                b,
                *(
                    (x - size * math.cos(direction + offset), y - size * math.sin(direction + offset))
                    for offset in (-0.52, 0.52)
                ),
            ],
            color,
        )
