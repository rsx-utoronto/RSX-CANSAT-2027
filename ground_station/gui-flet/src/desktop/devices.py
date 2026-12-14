"""Hardware-facing adapters. Only the station worker owns these handles."""

import math
import os
from dataclasses import dataclass

from .wire import JOYSTICK_BUTTONS


@dataclass(frozen=True)
class BadFrame:
    reason: str
    raw: bytes


class Framer:
    """Recover at the next CR or LF after a truncated or oversized line."""

    def __init__(self, limit=16384, *, preserve_errors=False):
        self.preserve_errors = preserve_errors
        self.limit = limit
        self.buffer = bytearray()
        self.discarding = False

    def accept(self, chunk):
        for char in chunk:
            if char in (10, 13):
                if self.discarding:
                    yield (
                        BadFrame(f"Over {self.limit} bytes; prefix only", bytes(self.buffer))
                        if self.preserve_errors
                        else None
                    )
                    self.discarding = False
                elif self.buffer:
                    try:
                        yield self.buffer.decode("utf-8")
                    except UnicodeDecodeError:
                        yield (
                            BadFrame("Invalid UTF-8", bytes(self.buffer)) if self.preserve_errors else None
                        )
                self.buffer.clear()
            elif not self.discarding:
                if len(self.buffer) >= self.limit:
                    self.discarding = True
                else:
                    self.buffer.append(char)


def detect_ports():
    from serial.tools.list_ports import comports

    return tuple((p.device, p.description or "Serial") for p in sorted(comports()))


class Radio:
    def __init__(self, name, baud, *, device=None):
        import serial

        self.name = name
        self.device = device or serial.Serial(port=name, baudrate=baud, timeout=0, write_timeout=0.4)
        self.reader = Framer(preserve_errors=True)

    def write(self, text, now):
        message = (text + "\r").encode("ascii")
        if self.device.write(message) != len(message):
            raise OSError("Incomplete serial write")

    def read(self, now):
        available = min(self.device.in_waiting, 32768)
        return list(self.reader.accept(self.device.read(available))) if available else []

    def close(self):
        self.device.close()


class Stick:
    """Keep display input separate from opt-in command forwarding."""

    def __init__(self):
        os.environ.setdefault("SDL_JOYSTICK_ALLOW_BACKGROUND_EVENTS", "1")
        os.environ.setdefault("SDL_VIDEODRIVER", "dummy")
        os.environ.setdefault("PYGAME_HIDE_SUPPORT_PROMPT", "1")
        import pygame

        self.pg = pygame
        pygame.display.init()
        pygame.joystick.init()
        self.current = None
        self.axes = None

    def sample(self):
        pg = self.pg
        buttons = []
        for e in pg.event.get():
            if (
                e.type == pg.JOYDEVICEREMOVED
                and self.current
                and e.instance_id == self.current.get_instance_id()
            ):
                self.current = self.axes = None
                # Surface the disconnect even when a replacement is already
                # plugged in. Do not silently hand forwarding to controller 2.
                return None, []
            if (
                e.type == pg.JOYBUTTONDOWN
                and self.current
                and e.instance_id == self.current.get_instance_id()
                and 0 <= e.button < len(JOYSTICK_BUTTONS)
            ):
                buttons.append(JOYSTICK_BUTTONS[e.button])
        if self.current is None and pg.joystick.get_count():
            self.current = pg.joystick.Joystick(0)
        if self.current is not None:
            self.axes = tuple(
                self.current.get_axis(i) if i < self.current.get_numaxes() else 0 for i in range(3)
            )
        return self.axes, buttons

    def close(self):
        self.pg.joystick.quit()
        self.pg.display.quit()


def clean_axes(axes):
    if len(axes) != 3 or not all(math.isfinite(a) for a in axes):
        raise ValueError("Expected three finite joystick readings")
    return tuple(0.0 if abs(a) < 0.05 else round(max(-1.0, min(1.0, a)), 5) for a in axes)
