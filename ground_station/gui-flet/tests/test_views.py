"""Portable geometry, status and UI action tests without opening a display."""

import asyncio
import io
import math
import random
import zipfile
from types import SimpleNamespace

import flet as ft
import pytest

from desktop.launch import native_environment
from desktop.operator import SECTIONS, Operator
from desktop.session import Station
from desktop.settings import ROOT, THEMES, Display, Options, layout, read_options
from flight.demo import CENTER, example_flight, frame
from flight.geo import ArchiveTiles, DirectoryTiles, Viewport, inverse, project, resolution
from flight.model import Player
from main import arguments, configure
from ui.common import Appearance
from ui.live import Dashboard
from ui.mapping import MapPane
from ui.orientation import Aircraft, rotate
from ui.plots import GRAPHS, Navigation, Plot, Scale


@pytest.mark.parametrize("point", [CENTER, (0, 0), (-84.999, -179.99), (84, 179.5)])
@pytest.mark.parametrize("zoom", [1, 15, 20])
def test_map_math(point, zoom):
    assert inverse(*project(point, zoom), zoom) == pytest.approx(point)
    assert resolution(point[0], zoom) > 0


def test_map_touch_geometry():
    v = Viewport((0, 179.999), 16)
    assert v.local(v.center, 320, 240) == pytest.approx((160, 120))
    assert 160 < v.local((0, -179.999), 320, 240)[0] < 300
    initial = v.center
    v.pan(12, -34)
    assert not v.tracking and v.local(initial, 320, 240) == pytest.approx((172, 86))
    v.fit_circle((*CENTER, 100), 640, 400)
    assert v.center == CENTER
    assert 100 / resolution(CENTER[0], v.zoom) <= 400 * 0.37
    cells = list(v.tiles(640, 400))
    assert len(cells) >= 6 and all(key[0] == v.zoom for key, _, _ in cells)


def test_offline_tiles_and_coverage(tmp_path):
    provider = DirectoryTiles(tmp_path / "xyz")
    assert "grid" in provider.check({})
    col = provider.path / "12" / "334"
    col.mkdir(parents=True)
    assert "2 of 2" in provider.check({12: (334, 336)})
    (col / "12.jpg").write_bytes(b"jpg")
    assert "1 of 2" in provider.check({12: (334, 336)})
    assert provider.check({12: (334, 335)}) == ""
    assert provider.get(12, 334, 12) == b"jpg" and provider.get(12, 334, 13) is None
    assert provider.get(12, 334, 12) == b"jpg" and provider.get.cache_info().hits > 0


def archive(names):
    data = io.BytesIO()
    with zipfile.ZipFile(data, "w") as package:
        for name, content in names.items():
            package.writestr(name, content)
    return data.getvalue()


def test_archive_index_and_unrelated_contents():
    tile_set = ArchiveTiles(archive({"myarea/12/334/12.PNG": b"tile", "note.txt": b"ignored"}))
    assert tile_set.get(12, 334, 12) == b"tile" and tile_set.get(13, 334, 12) is None
    with pytest.raises(ValueError):
        ArchiveTiles(archive({"../bad.txt": b"ignored"}))


def test_resolution_and_binding():
    screens = [Display(-1920, 180, 1920, 540), Display(0, 0, 1600, 900)]
    views = ("live_data", "command_panel")
    prefs = read_options(ROOT / "config.toml")
    targets = layout(views, prefs.windows, screens, False)
    assert targets["live_data"] == Display(0, 0, 1600, 900, "fullscreen")
    assert targets["command_panel"] == Display(-1920, 180, 1920, 540, "fullscreen")
    assert all(s.mode == "windowed" for s in layout(views, {}, screens[:1], False).values())
    assert all(s.mode == "windowed" for s in layout(views, {}, screens, True).values())
    assert all(s.mode == "windowed" for s in layout(views, {}, [], False).values())
    forced = layout(views, {"command_panel": {"monitor": 1, "display_mode": "borderless"}}, screens, False)
    assert forced["command_panel"].x == 0 and forced["live_data"].x < 0
    assert forced["command_panel"].mode == "borderless"
    with pytest.raises(ValueError):
        layout(views, {name: {"monitor": 0} for name in views}, screens, False)
    with pytest.raises(ValueError):
        layout(views, {views[0]: {"display_mode": "invalid"}}, screens, False)


def test_settings_and_custom_palette(tmp_path):
    cfg = tmp_path / "station.toml"
    cfg.write_text(
        "night_mode=true\nhigh_contrast_mode=true\nteam=42\n"
        'profile="site.txt"\n[map.tile_checker]\nenabled=false\n[map.tile_checker.ranges]\n'
        '15=[123,124]\n[themes.black_high_contrast]\naccent="#ffbb00"\n'
    )
    opts = read_options(cfg)
    assert not opts.check_tiles and opts.ranges == {15: (123, 124)} and opts.team == "42"
    assert opts.theme == "black_high_contrast" and opts.profile == tmp_path / "site.txt"
    assert Appearance(opts.theme, opts.colors).colors.accent == "#ffbb00"
    with pytest.raises(ValueError):
        Appearance("night", {"night": {"accent": "invalid"}})


@pytest.mark.parametrize(
    "bad",
    [
        'team="12,34"',
        'theme="unknown"',
        'mechanism_ids="?"',
        "history_samples=1",
        "view_seconds=-10",
        "stale_seconds=nan",
        "[map]\ncenter=[92,80]",
    ],
)
def test_reject_invalid_configuration(tmp_path, bad):
    cfg = tmp_path / "station.toml"
    cfg.write_text(bad)
    with pytest.raises(ValueError):
        read_options(cfg)


def test_legacy_theme_and_optional_tile_check(tmp_path):
    cfg = tmp_path / "settings.toml"
    cfg.write_text(
        'night_mode = true\n[modes.night.palette]\nWindow="#0B1520"\n'
        'Base="#202632"\nAccent="#AA7744"\n[themes.night]\naccent="#ffcf75"\n'
        "[map.tile_checker.ranges]\n12=[3,2]\n14=[2,4]\n"
    )
    opts = read_options(cfg)
    assert opts.theme == "night" and opts.ranges == {14: (2, 4)}
    assert opts.colors["night"] == {"bg": "#0B1520", "card": "#202632", "accent": "#ffcf75"}
    assert opts.output == ROOT / "output" and opts.tiles == tmp_path / "media" / "tiles"


def test_cli_aliases_and_replay_separation(tmp_path, monkeypatch):
    flags = arguments(["-psim", "-vis", "-debug", "--omit-screen-resolution", "--theme", "day"])
    cfg, roles, player = configure(flags)
    assert flags.demo and flags.debug and flags.windowed and cfg.theme == "day"
    assert roles == ["live_data", "command_panel", "orientation"] and player is None
    assert configure(arguments(["-g"]))[1] == ["live_data"]
    assert configure(arguments(["-c"]))[1] == ["command_panel"]
    assert configure(arguments(["--replay"]))[2].position == 38
    csv = tmp_path / "example.csv"
    csv.write_text(frame(4) + "\n" + frame(5))
    _, roles, reader = configure(arguments(["--replay", str(csv), "--vis"]))
    assert roles == ["live_data", "orientation"] and reader.label == "example.csv"
    for args in (["-c", "--replay"], ["--demo", "--replay"], ["-g", "-c"]):
        with pytest.raises(SystemExit):
            arguments(args)
    monkeypatch.setenv("FLET_FORCE_WEB_SERVER", "true")
    with pytest.raises(RuntimeError):
        native_environment()


def test_scale_precision_independence_and_extremes():
    v = Scale.for_values([7.9, None, 8.1], 4)
    i = Scale.for_values([300, 2100], 4)
    assert v.high < 10 < i.high and v.precision > 0
    assert i.project(i.low, 40, 170) == 170 and i.project(i.high, 40, 170) == 40
    assert GRAPHS[1].keys == ("VOLTAGE", "CURRENT")
    assert GRAPHS[2].keys != GRAPHS[-1].keys
    rng = random.Random(15)
    for rows in [2, 3, 4, 6]:
        for _ in range(500):
            values = [rng.uniform(-1, 1) * 10 ** rng.randint(-8, 19) for _ in range(rng.randint(1, 6))]
            scale = Scale.for_values(values, rows)
            assert scale.low <= min(values) <= max(values) <= scale.high
            assert scale.high > scale.low
            assert all(math.isfinite(scale.project(x, 0, 100)) for x in values)


def test_chart_time_navigation_and_reset():
    reader = Player(example_flight())
    reader.seek(60)
    data = reader.snapshot().flight
    nav = Navigation(20)
    assert nav.interval(data) == (40, 60)
    nav.inspect(data, 0.5)
    assert nav.selection.seconds == 50
    nav.zoom(data, 0.5)
    assert nav.interval(data) == (45, 55)
    nav.pan(data, -0.5)
    assert nav.interval(data) == (40, 50) and not nav.selection
    nav.pan(data, -100)
    assert nav.interval(data) == (0, 10)
    nav.reset()
    assert nav.anchor is None and nav.span == 20


class Page:
    def __init__(self, w=1600, h=900):
        self.width, self.height = w, h
        self.services = []
        self.dialogs = []
        self.web = self.pyodide = False

    def show_dialog(self, dialog):
        self.dialogs.append(dialog)

    def pop_dialog(self):
        return self.dialogs.pop()


@pytest.mark.parametrize(
    ("width", "height"), [(1600, 900), (1920, 540), (1280, 720), (1024, 640), (390, 844)]
)
def test_dashboard_breakpoints_graphs_and_display_settings(width, height):
    page = Page(width, height)
    player = Player(example_flight())
    player.seek(38)
    view = Dashboard(page, player, Appearance(), replay=True)
    view.refresh()
    assert bool(view.player) and len(page.services) == 2
    assert view.header.phase.value == "APOGEE"
    if not view.compact:
        assert len([i for i in view.instruments if isinstance(i, Plot)]) == 5
    for panel in [0, 1, 2, 3, 4, "map", "attitude", "details"]:
        view.expand(panel)
        if panel == "details":
            assert len(view.details.controls) >= 20
        else:
            assert view.instruments[0].control is not None
        view.expand(panel)
    old = view.player.slider
    view.player.skip(-5)
    assert player.position == 33 and view.player.slider is old
    view.look.choose(page, view.rebuild)
    assert page.dialogs[-1].content.controls
    for name in THEMES:
        view.look.name = name
        view.refresh()
        assert page.bgcolor == view.p.bg


def test_view_workflow_map_gyro_and_plot_touch():
    page = Page()
    reader = Player(example_flight())
    reader.seek(30)
    view = Dashboard(page, reader, Appearance())
    view.refresh()
    chart = view.instruments[0]
    asyncio.run(chart.pick(SimpleNamespace(local_position=ft.Offset(chart.left, 0))))
    assert view.nav.selection.seconds == 0
    view.navigate("zoom", 0.5)
    assert view.nav.span == 25
    view.navigate("follow")
    gps = next(item for item in view.instruments if isinstance(item, MapPane))
    asyncio.run(gps.scale_start(None))
    asyncio.run(gps.drag(SimpleNamespace(focal_point_delta=ft.Offset(12, 3), pointer_count=2, scale=2)))
    assert gps.view.zoom == 16 and not gps.view.tracking
    gps.recenter()
    assert gps.view.center == reader.snapshot().flight.trail[-1]
    view.expand("attitude")
    model = view.instruments[0]
    assert isinstance(model, Aircraft)
    model.change_source()
    assert model.gyro
    asyncio.run(model.orbit(SimpleNamespace(local_delta=ft.Offset(20, 300))))
    assert model.tilt == 89
    model.reset()
    assert model.tilt == 34
    assert math.hypot(*rotate((1, 2, 3), 43, -1, 60)) == pytest.approx(math.sqrt(14))


@pytest.mark.parametrize("shape", [(1920, 540), (960, 500), (480, 750)])
def test_operator_rail_tabs_confirmation_and_validation(shape, tmp_path):
    cfg = Options(output=tmp_path)
    station = Station(cfg)
    jobs = []
    source = SimpleNamespace(snapshot=station.snapshot, submit=jobs.append)
    page = Page(*shape)
    console = Operator(page, source, Appearance(), cfg)
    console.refresh()
    assert len(console.panes) == (2 if shape[0] >= 1360 else (1 if shape[0] >= 880 else 0))
    for i in range(len(SECTIONS)):
        console.switch(i)
        assert console.form.controls
    console.submit("gps", ("90", "bad", "5"))
    assert not jobs and page.pop_dialog().title.value == "Check input"
    console.submit("connect", ("SIM",))
    station.dispatch(jobs.pop())
    console.refresh()
    review = console.submit("servo", ("2", "12"))
    assert review and not jobs
    assert review.content.controls[-1].value == "CMD,1011,MEC,SERVO:2|12"
    asyncio.run(review.actions[0].on_click(None))
    assert not jobs and not console.confirmation
    review = console.submit("dc", ("100",))
    asyncio.run(review.actions[1].on_click(None))
    assert jobs.pop().action == "dc"
    stale = console.submit("reset_processor")
    station.disconnect()
    console.refresh()
    assert not page.dialogs
    asyncio.run(stale.actions[1].on_click(None))
    assert not jobs


def test_pending_controller_review_closes_on_device_change(tmp_path):
    cfg = Options(output=tmp_path)
    station = Station(cfg)
    jobs = []
    page = Page(1920, 540)
    source = SimpleNamespace(snapshot=station.snapshot, submit=jobs.append)
    console = Operator(page, source, Appearance(), cfg)
    station.connect("SIM")
    try:
        station.receive("$ MSG:Flight ctrl manual")
        station.joystick((0, 0, 0), ())
        console.refresh()
        old = console.submit("forward")
        station.joystick(None, ())
        station.joystick((0, 0.3, 0), ())
        console.refresh()
        assert not page.dialogs
        asyncio.run(old.actions[1].on_click(None))
        assert not jobs
        new = console.submit("forward")
        asyncio.run(new.actions[1].on_click(None))
        assert station.dispatch(jobs.pop()) and station.forward
        console.refresh()
        console.submit("end_forward")
        console.submit("end_forward")
        for ticket in jobs:
            assert station.dispatch(ticket) and not station.forward
        assert len(jobs) == 2 and not page.dialogs
    finally:
        station.disconnect()


def test_operator_keypad_and_transfer_guard(tmp_path):
    cfg = Options(output=tmp_path)
    station = Station(cfg)
    page = Page(1920, 540)
    console = Operator(page, station, Appearance(), cfg)
    console.refresh()
    control = console.numeric("angle", "Angle")
    dialog = console.keypad("angle", "Angle", control)
    field = dialog.content.controls[0]
    field.value = "NaN"
    asyncio.run(dialog.actions[1].on_click(None))
    assert field.error and page.dialogs
    field.value = "-42"
    asyncio.run(dialog.actions[1].on_click(None))
    assert console.edit["angle"] == "-42" and not page.dialogs
    console.panes[0].toggle()
    held = console.panes[0].shown
    station.note("new log line")
    console.switch(3)
    assert console.panes[0].shown == held
    console.panes[0].resume()
    assert console.panes[0].shown != held
    station.receive("$LOGFILE:BEGIN")
    console.refresh()
    assert console.mask.visible and "1 line" in console.progress.value
    station.receive("$LOGFILE:END")
    console.refresh()
    assert not console.mask.visible
    station.disconnect()
