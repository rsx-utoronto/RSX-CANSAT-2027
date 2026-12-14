"""Desktop configuration and monitor assignment in logical pixels."""

import logging
import math
import re
import sys
import tomllib
from dataclasses import dataclass, field
from pathlib import Path

from flight.demo import CENTER

ROOT = (
    Path(sys.executable).resolve().parent
    if getattr(sys, "frozen", False)
    else Path(__file__).resolve().parents[2]
)
DEFAULTS = {"live_data": (1600, 900), "command_panel": (1920, 540)}
THEMES = ("day", "night", "high_contrast", "black_high_contrast")
logger = logging.getLogger(__name__)


@dataclass
class Options:
    team: str = "1011"
    baud: int = 57600
    mechanism_ids: str = "numeric"
    camera_ids: str | None = None
    joystick_ids: str | None = None
    pressure_reference: str = "launch"
    tiles: Path = ROOT / "tiles"
    output: Path = ROOT / "output"
    profile: Path | None = None
    capacity: int = 500
    horizon: float = 50
    stale: float = 3
    theme: str = "night"
    colors: dict = field(default_factory=dict)
    summary_strip: bool = True
    phase_pulse: bool = True
    check_tiles: bool = True
    ranges: dict = field(default_factory=dict)
    center: tuple = CENTER
    zoom: int = 15
    windows: dict = field(default_factory=dict)

    def ids_for(self, action, *, selected=True, joystick=False):
        """A legacy dropdown starts numeric; controller buttons never select it."""
        override = self.joystick_ids if joystick else self.camera_ids if action == "camera" else None
        style = override or self.mechanism_ids
        if style == "legacy":
            return "labels" if selected and not joystick else "numeric"
        return style


def palette_options(config):
    """Map legacy palette roles, then prefer explicit Flightdesk design tokens."""
    keys = {
        "Window": "bg",
        "Base": "card",
        "Button": "raised",
        "Mid": "line",
        "WindowText": "text",
        "Link": "blue",
        "Accent": "accent",
        "AlternateBase": "selected",
        "ButtonText": "button_text",
        "Text": "input_text",
        "Highlight": "highlight",
        "HighlightedText": "highlight_text",
        "PlaceholderText": "quiet",
    }
    result = {}
    for name in THEMES:
        mode = config.get("modes", {}).get(name, {})
        old = mode.get("palette", {})
        result[name] = {
            new: old[k]
            for k, new in keys.items()
            if isinstance(old.get(k), str) and re.fullmatch("#[0-9a-fA-F]{6}", old[k])
        }
        overrides = dict(config.get("themes", {}).get(name, {}))
        for group in ("logs", "status", "inputs", "graph", "visualization"):
            tokens = {**mode.get(group, {}), **overrides.pop(group, {})}
            if tokens:
                if group == "graph" and "graph" in mode:
                    tokens.setdefault("pen_width", 3)
                result[name][group] = tokens
        result[name].update(overrides)
    return result


def read_options(path):
    path = Path(path).resolve()
    config = tomllib.loads(path.read_text(encoding="utf-8-sig"))
    legacy = (
        ("black_high_contrast" if config.get("night_mode") else "high_contrast")
        if config.get("high_contrast_mode")
        else ("night" if config.get("night_mode") else "day")
    )
    chart = config.get("map", {})
    check = chart.get("tile_checker", {})
    legacy_file = "modes" in config
    opts = Options(
        team=str(config.get("team", "1011")),
        baud=int(config.get("baud", 57600)),
        mechanism_ids=config.get("mechanism_ids", "numeric"),
        camera_ids=config.get("camera_ids"),
        joystick_ids=config.get("joystick_ids"),
        pressure_reference=config.get("pressure_reference", "sea_level" if legacy_file else "launch"),
        tiles=path.parent / config.get("tiles", "media/tiles" if legacy_file else "tiles"),
        output=path.parent / config.get("output", ROOT / "output" if legacy_file else "output"),
        profile=path.parent / config["profile"] if config.get("profile") else None,
        capacity=int(config.get("history_samples", 500)),
        horizon=float(config.get("view_seconds", 50)),
        stale=float(config.get("stale_seconds", 3)),
        theme=config.get("theme", legacy),
        colors=palette_options(config),
        summary_strip=config.get("summary_strip", True),
        phase_pulse=config.get("phase_pulse", True),
        check_tiles=check.get("enabled", True),
        center=tuple(map(float, chart.get("center", CENTER))),
        zoom=int(chart.get("zoom", 15)),
        windows=config.get("windows", {}),
    )
    if not re.fullmatch(r"[0-9]{1,10}", opts.team) or not 0 < opts.baud <= 4000000:
        raise ValueError("Check team and baud in configuration")
    if (
        opts.mechanism_ids not in ("numeric", "labels", "legacy")
        or opts.camera_ids not in (None, "numeric", "labels", "legacy")
        or opts.joystick_ids not in (None, "numeric", "labels")
        or opts.theme not in THEMES
    ):
        raise ValueError("Invalid camera, mechanism or joystick ID format, or theme")
    if opts.pressure_reference not in ("launch", "sea_level"):
        raise ValueError("pressure_reference must be launch or sea_level")
    if legacy_file and not opts.profile:
        profile = path.parent / "media" / f"team{opts.team}_sim_data.txt"
        if profile.is_file():
            opts.profile = profile
    if not (
        2 <= opts.capacity <= 100000
        and 1 <= opts.horizon <= 86400
        and math.isfinite(opts.stale)
        and opts.stale > 0
    ):
        raise ValueError("Invalid history, view duration or stale threshold")
    if not (
        len(opts.center) == 2
        and abs(opts.center[0]) <= 90
        and abs(opts.center[1]) <= 180
        and 1 <= opts.zoom <= 20
    ):
        raise ValueError("Invalid map center or zoom")
    for key, bounds in check.get("ranges", {}).items():
        try:
            z = int(key)
            a, b = map(int, bounds)
            if not (0 <= z <= 20 and 0 <= a < b <= 2**z and b - a <= 5000):
                raise ValueError("Invalid range")
            opts.ranges[z] = (a, b)
        except (TypeError, ValueError, OverflowError):
            logger.warning("Ignoring invalid map.tile_checker range for zoom %s", key)
    return opts


@dataclass(frozen=True)
class Display:
    x: int
    y: int
    width: int
    height: int
    mode: str = "windowed"


def monitors():
    try:
        from screeninfo import get_monitors

        return [Display(m.x, m.y, m.width, m.height) for m in get_monitors()]
    except Exception as exc:  # noqa: BLE001 - tolerate platform-specific monitor discovery failures
        print(f"Monitor detection unavailable: {exc}", file=sys.stderr)
        return []


def layout(roles, windows, screens, windowed):
    result = {}
    free = set(range(len(screens)))
    reserved = {}
    for role in roles:
        if role == "orientation":
            continue
        index = windows.get(role, {}).get("monitor")
        if index is not None:
            if type(index) is not int or index < 0:
                raise ValueError(f"Invalid monitor for {role}")
            if index >= len(screens):
                continue  # a display was unplugged; try the remaining outputs
            if index in reserved.values() and len(screens) > 1:
                raise ValueError("Choose different monitors for live data and operator")
            reserved[role] = index
            free.discard(index)
    for i, role in enumerate(roles):
        config = windows.get(role, {})
        w, h = map(int, config.get("resolution", DEFAULTS.get(role, (920, 720))))
        mode = config.get("display_mode", "fullscreen")
        if w < 1 or h < 1 or mode not in ("fullscreen", "borderless", "windowed"):
            raise ValueError(f"Invalid window settings for {role}")
        if not screens:
            result[role] = Display(25 + i * 40, 25 + i * 40, min(1180, w), min(720, h))
            continue
        choices = free or set(range(len(screens)))
        index = reserved.get(role)
        if index is None:
            index = min((abs(screens[j].width - w) + abs(screens[j].height - h), j) for j in choices)[1]
        if role != "orientation":
            free.discard(index)
        s = screens[index]
        if windowed or len(screens) == 1 and len(roles) > 1 or role == "orientation":
            mode = "windowed"
        if mode == "windowed":
            width, height = min(w, int(s.width * 0.93)), min(h, int(s.height * 0.83))
            x = s.x + (s.width - width) // 2
            y = s.y + (s.height - height) // 2
            if len(screens) == 1 and len(roles) > 1:
                y = s.y + (30 if i == 0 else max(38, s.height - height - 82))
            result[role] = Display(x, y, width, height)
        elif mode == "borderless":
            result[role] = Display(s.x, s.y, min(w, s.width), min(h, s.height), mode)
        else:
            result[role] = Display(s.x, s.y, s.width, s.height, mode)
    return result
