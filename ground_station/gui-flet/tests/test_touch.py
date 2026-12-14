"""Exercise the actual Flet controls without connecting a device."""

import asyncio
import csv
import io
import xml.etree.ElementTree as ET
from types import SimpleNamespace

import flet as ft
import flet.canvas as cv
import pytest
from test_views import Page

from desktop.operator import Operator
from desktop.session import Station
from desktop.settings import ROOT, Options, read_options
from flight.demo import example_flight, frame
from flight.model import Flight, Player
from flight.telemetry import decode_line
from ui.chart_tools import axes_dialog, chart_csv, chart_svg, matplotlib_program, validate_range
from ui.common import Appearance
from ui.live import Dashboard
from ui.mapping import MapPane
from ui.orientation import Aircraft, Instruments
from ui.plots import clipped_curves


def dashboard(index):
    player = Player(example_flight())
    player.seek(60)
    view = Dashboard(Page(), player, Appearance(), replay=True)
    view.expand(index)
    return view, view.instruments[0]


def click(control):
    asyncio.run(control.on_click(None))


@pytest.mark.parametrize("index", range(5))
def test_plot_exports_are_numeric_and_preserve_axis_layout(index):
    _, plot = dashboard(index)
    rows = list(csv.reader(io.StringIO(chart_csv(plot.graph, plot.visible).decode())))
    assert len(rows) == len(plot.visible) + 1
    assert rows[0] == ["MISSION_TIME", "PACKET_COUNT", "PLOT_SECONDS", "LATE", *plot.graph.keys]
    assert rows[1][0] == plot.visible[0].fields["MISSION_TIME"]
    svg = chart_svg(plot.graph, plot.w, plot.h, plot.canvas.shapes, plot.background)
    root = ET.fromstring(svg)
    assert root.tag.endswith("svg")
    assert len(root.findall(".//{*}polyline")) >= len(plot.graph.keys)
    script = matplotlib_program(plot.graph, plot.visible, plot.limits, plot.scales)
    compile(script, "<export>", "exec")
    assert (b"twinx" in script) == (index == 1)
    assert all(key.encode() in script for key in plot.graph.keys)


def test_twin_axis_keypad_fixed_ranges_and_auto():
    owner, plot = dashboard(1)
    dialog = axes_dialog(plot)
    fields = dialog.content.controls
    for row, side, number in (
        (2, 0, "12"),
        (2, 1, "35"),
        (4, 0, "11.5"),
        (4, 1, "13"),
        (6, 0, "200"),
        (6, 1, "2100"),
    ):
        click(fields[row].controls[side])
        pad = owner.page.dialogs[-1]
        pad.content.controls[0].value = number
        click(pad.actions[-1])
    click(dialog.actions[-1])
    assert plot.limits == (12, 35)
    assert [(s.low, s.high) for s in plot.scales] == [(11.5, 13), (200, 2100)]
    assert plot.visible[0].seconds == 12 and plot.visible[-1].seconds == 35
    assert not owner.page.dialogs
    owner.navigate("zoom", 0.5)
    assert plot.limits == (17.75, 29.25)
    assert owner.nav.interval(owner.data) == (10, 60)
    dialog = axes_dialog(plot)
    click(dialog.actions[0])
    assert plot.limits == (0, 60) and not owner.nav.axes
    owner.navigate("follow")
    assert plot.limits == (10, 60)


@pytest.mark.parametrize(("low", "high"), [(0, 0), (2, -1), (1, float("inf")), (float("nan"), 22)])
def test_axis_limits_validate_before_mutation(low, high):
    with pytest.raises(ValueError):
        validate_range(low, high)


def test_plot_touches_zoom_pan_and_clipping():
    owner, plot = dashboard(1)

    def point(x, y):
        return SimpleNamespace(local_position=ft.Offset(x, y))

    async def drag():
        await plot.begin(point(plot.left + 80, plot.top + 80))
        await plot.drag_move(point(plot.right - 80, plot.bottom - 80))
        await plot.finish(None)

    plot.change_mode()
    assert owner.nav.mode == "Pan"
    asyncio.run(drag())
    a = plot.limits
    assert len(owner.nav.axes) == 2
    plot.change_mode()
    assert owner.nav.mode == "Box zoom"
    asyncio.run(drag())
    b = plot.limits
    assert a[0] < b[0] < b[1] < a[1] and not plot.drag_box
    plot.change_mode()
    assert owner.nav.mode == "Inspect"
    segments = list(clipped_curves([(0, -10), (1, 10), (2, 30), (3, -10)], 0, 20))
    assert segments == [[(0.5, 0), (1, 10), (1.5, 20)], [(2.25, 20), (2.75, 0)]]


def test_same_time_packet_can_be_pinned_and_stepped():
    player = Player([decode_line(frame(n).replace(f"00:00:0{n}", "00:00:00", 1)) for n in range(4)])
    view = Dashboard(Page(), player, Appearance(), replay=True)
    view.refresh()
    view.player.step(1)
    assert view.data.count == 2
    view.player.step(-1)
    assert view.data.count == 1
    player.seek(player.finish)
    view.expand(1)
    view.nav.all_points(view.data, 1)
    chart = view.instruments[0]
    for i in range(4):
        pos = ft.Offset(chart.left + i * (chart.right - chart.left) / 3, chart.top)
        asyncio.run(chart.pick(SimpleNamespace(local_position=pos)))
        assert view.nav.selection.serial == i + 1


def test_approach_persists_through_post_landing_samples_and_scrub():
    player = Player([decode_line(frame(n)) for n in range(560)])
    player.seek(player.finish)
    view = Dashboard(Page(), player, Appearance(), replay=True)
    view.expand(0)
    plot = view.instruments[0]
    assert plot.visible[-1].seconds == 52 and plot.visible[0].seconds == 2
    assert plot.freeze_button.visible
    plot.change_freeze()
    assert plot.visible[-1].seconds == 559
    plot.change_freeze()
    player.seek(43)
    view.refresh()
    assert not plot.freeze_button.visible and plot.visible[-1].seconds == 43


def test_phase_order_and_summary_include_feedback_without_opening_details(tmp_path):
    cfg = Options(output=tmp_path)
    station = Station(cfg)
    station.connect("SIM")
    try:
        station.joystick((-0.7, 0.5, 0.2), ())
        station.receive("$ MSG:Altitude calibrated")
        for i, name in enumerate(("ASCENT", "DESCENT", "PROBE_RELEASE", "DESCENT")):
            station.receive(frame(i, stage=name))
        view = Dashboard(Page(), station, Appearance())
        view.refresh()
        assert [label.value for label in view._phase_labels(False)] == [
            "Probe Release",
            "Descent",
            "Payload Release",
        ]
        full = [label.value for label in view._phase_labels(True)]
        assert "Apogee · Skipped" in full and "Probe Release · Previous" in full
        assert [c.value for c in view.metrics][1:5] == [
            "12:00:03",
            "CX:ON",
            "Calibrated",
            "-0.70  /  +0.50  /  +0.20",
        ]
        instrument = next(i for i in view.instruments if isinstance(i, Instruments))
        words = [s.value for s in instrument.canvas.shapes if isinstance(s, cv.Text)]
        assert "+10" in words and "-10" in words and any(s.startswith("HDG") for s in words)
        view.look.summary = False
        view.refresh()
        assert not view.metrics
    finally:
        station.disconnect()


def test_vector_indicators_smooth_and_expire_independently_without_updates(tmp_path, monkeypatch):
    now = 10
    station = Station(Options(output=tmp_path), clock=lambda: now)
    station.connect("SIM")
    try:
        station.receive(frame(2))
        station.receive(frame(3))
        monkeypatch.setattr("ui.live.time.monotonic", lambda: now)
        view = Dashboard(Page(), station, Appearance(), flight_only=True)
        view.refresh()
        model = view.instruments[0]
        assert isinstance(model, Aircraft)
        assert model.opacity == (1, 1, 1)
        assert view.data.pose.speed_arrow.vector != view.data.pose.speed
        now += 3
        view.refresh()
        assert model.opacity == (0.67, 0.67, 0.67)
        now += 2
        view.refresh()
        assert model.opacity == (0, 0, 0)
        assert not model.aging()
        f = Flight()
        f.add(decode_line(frame(1)))
        f.add(decode_line(",".join(frame(5).split(",")[:31])))
        assert f.pose.accel_arrow.opacity(5) == pytest.approx(1 / 3)
        assert f.pose.speed_arrow.opacity(5) == 1
    finally:
        station.disconnect()


def test_history_browse_both_panes_and_keep_hold_on_resize(tmp_path):
    cfg = Options(output=tmp_path)
    station = Station(cfg)
    page = Page(1920, 540)
    for n in range(601):
        station.note(f"input {n}", inbound=True)
        station.note(f"output {n}")
    ui = Operator(page, station, Appearance(), cfg)
    ui.refresh()
    tx, rx = ui.panes
    assert len(tx.shown) == len(rx.shown) == 120
    assert tx.pages.visible and rx.pages.visible
    for _ in range(5):
        rx.browse(-1)
    assert rx.shown[0].text == "input 0" and len(rx.shown) == 1
    station.note("next", inbound=True)
    station.note("more")
    ui.switch(2)
    tx, rx = ui.panes
    assert tx.shown[-1].text == "more" and rx.shown[0].text == "input 0"
    rx.browse(1)
    assert rx.shown[0].text == "input 1"
    rx.resume()
    assert rx.shown[-1].text == "next" and not rx.hold


def test_legacy_dropdown_review_matches_the_sent_message(tmp_path):
    cfg = Options(output=tmp_path, mechanism_ids="legacy")
    station = Station(cfg)
    station.connect("SIM")
    try:
        jobs = []
        console = Operator(
            Page(1920, 540),
            SimpleNamespace(snapshot=station.snapshot, submit=jobs.append),
            Appearance(),
            cfg,
        )
        console.switch(4)
        for selected, expected in ((False, "0"), (True, "WING DEPLOYMENT")):
            if selected:
                dropdown = console.form.controls[-1].controls[0]
                asyncio.run(dropdown.on_select(SimpleNamespace(control=SimpleNamespace(value="2"))))
            console.request("release", "device")
            dialog = console.page.dialogs[-1]
            wire = dialog.content.controls[-1].value
            assert wire == "CMD,1011,MEC,REL:" + expected
            click(dialog.actions[1])
            assert station.dispatch(jobs.pop()) and station.link.sent[-1] == wire
    finally:
        station.disconnect()


def test_target_preview_then_next_fix_and_explicit_pan(tmp_path):
    base = Station(Options(output=tmp_path))
    base.connect("SIM")
    try:
        base.receive(frame(1))
        view = Dashboard(Page(), base, Appearance())
        view.refresh()
        pane = next(i for i in view.instruments if isinstance(i, MapPane))
        base.target = (*view.data.trail[0], 120.0)
        view.refresh()
        assert not view.map.tracking
        assert len(pane.markers(pane.w / 2, pane.h / 2)) == 2
        asyncio.run(pane.tap(SimpleNamespace(local_position=ft.Offset(pane.w / 2, pane.h / 2))))
        assert "Radius · 120 m" in view.page.pop_dialog().content.value
        base.receive(frame(4))
        view.refresh()
        assert view.map.tracking and view.map.center == view.data.latest.gps
        pane.fit_target()
        view.map.pan(10, 10)
        location = view.map.center
        base.receive(frame(5))
        view.refresh()
        assert view.map.center == location and not view.map.tracking
    finally:
        base.disconnect()


def test_legacy_role_groups_and_new_overrides(tmp_path):
    cfg = tmp_path / "test.toml"
    cfg.write_text("""
    night_mode=true
    [modes.night.graph]
    axis_text="w"
    pen_colors=[[0,255,0],[255,0,0]]
    marker_fill=[10,20,30,200]
    [modes.night.inputs]
    background="#c1c2c3"
    [modes.night.logs]
    sat_error="red"
    overlay_background="rgba(0, 0, 0, 215)"
    [themes.night.graph]
    pen_width=4
    """)
    opt = read_options(cfg)
    colors = Appearance(opt.theme, opt.colors).colors
    assert colors.role("graph", "axis_text", "") == "#FFFFFF"
    assert colors.role("graph", "marker_fill", "") == "#C80A141E"
    assert colors.trace(0) == "#00FF00" and colors.trace(1) == colors.trace(2) == "#FF0000"
    assert colors.role("graph", "pen_width", None) == 4
    assert colors.role("logs", "overlay_background", "") == "#D7000000"
    assert colors.role("logs", "sat_error", "") == "#FF0000"
    assert set(read_options(ROOT / "config.toml").ranges) == set(range(12, 20))
