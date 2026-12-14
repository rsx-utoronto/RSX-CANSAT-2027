"""Boundary cases found when comparing the 2026 workflow with Flightdesk."""

import csv
import importlib
from itertools import pairwise

import pytest

from desktop.devices import BadFrame, Framer
from desktop.launch import native_backend
from desktop.session import Station
from desktop.settings import Options, read_options
from desktop.simulation import Simulator, rehearsal_profile
from desktop.wire import RELEASES, Request
from flight.demo import frame
from flight.model import Flight, Player
from flight.telemetry import (
    QUAT,
    RADIO,
    RECEIVER,
    VELOCITY,
    XYZ,
    ImportReport,
    decode_line,
    read_flight,
)


def change(t, **per_field):
    fields = frame(t).split(",")
    for key, value in per_field.items():
        fields[RADIO.index(key)] = str(value)
    return ",".join(fields)


def contents(path):
    with path.open(encoding="utf-8", newline="") as stream:
        return list(csv.DictReader(stream))


@pytest.mark.parametrize("n", [6, 10, 22, 23, 24, 28, 31, 33, 34])
def test_wire_prefix_and_separator_do_not_insert_a_receiver_counter(n):
    raw = ",".join(frame(7).split(",")[:n])
    packet = decode_line(raw)
    for text in [raw, raw + ","]:
        parsed = decode_line(text)
        assert parsed.fields.get("FLIGHT_CTRL", "") == packet.fields.get("FLIGHT_CTRL", "")
        assert parsed.values == packet.values
        assert "PACKET_RECV" not in parsed.fields
    assert packet.vector(QUAT) is not None if n >= 28 else packet.vector(QUAT) is None


def test_layout_is_not_guessed_if_ambiguous():
    raw = change(7, ACCEL_Z="")
    received = decode_line(raw).csv_row(4)
    for row in (raw, raw + ",", ",".join(received), ",".join(RECEIVER) + "\n" + ",".join(received)):
        parsed = read_flight(row)[0]
        assert parsed.fields["FLIGHT_CTRL"] == "AUTONOMOUS"
        assert parsed.values["ACCEL_Z"] is None
        assert parsed.vector(QUAT) == decode_line(frame(7)).vector(QUAT)
    assert decode_line(frame(4) + ",").vector(VELOCITY) == decode_line(frame(4)).vector(VELOCITY)
    for row in [
        ",".join(received),
        frame(1) + ",,",
        frame(1) + ",abc",
        change(1, FLIGHT_CTRL="0.988248"),
        change(1, TEAM_ID="bad"),
        change(1, PACKET_COUNT="3.4"),
    ]:
        with pytest.raises(ValueError):
            decode_line(row, recover=True)


def test_bad_sensor_retains_sample_but_forensic_log_retains_original(tmp_path):
    base = Station(Options(output=tmp_path))
    base.connect("SIM")
    try:
        noisy = change(4, TEMPERATURE="ERR", CURRENT="NaN", QUATERNION_Z="inf", CAM_STATUS="1.0")
        base.receive(noisy)
        base.receive("broken,payload")
        base.receive("$ MSG:Booted")
        reader = Framer(6, preserve_errors=True)
        invalid = list(reader.accept(b"bad\xff\n1234567\r\n"))
        for item in invalid:
            assert isinstance(item, BadFrame)
            base.receive(item)
        base.receive(frame(5) + ",")
        state = base.snapshot()
        assert state.flight.count == 2 and state.flight.partial == 1 and state.rejected == 3
        first = state.flight.packets[0]
        assert first.fields["CAM_STATUS"] == "1"
        assert first.values["ALTITUDE"] == decode_line(frame(4)).values["ALTITUDE"]
        assert first.values["TEMPERATURE"] is None and first.values["CURRENT"] is None
        assert first.vector(QUAT) is None and first.vector(XYZ)
        folder = base.recorder.folder
    finally:
        base.disconnect()
    rejected = contents(folder / "rejected_input.csv")
    assert [r["KIND"] for r in rejected] == ["Partial", "Rejected", "Rejected", "Rejected"]
    assert rejected[0]["RAW"] == noisy and "TEMPERATURE" in rejected[0]["REASON"]
    assert rejected[1]["RAW"] == "broken,payload" and all(r["UTC"] and r["REASON"] for r in rejected)
    assert "\\xff" in rejected[2]["RAW"] and "123456" in rejected[3]["RAW"]
    recording = folder / "telemetry_data.csv"
    assert contents(recording)[0]["TEMPERATURE"] == ""
    assert len(read_flight(recording.read_text())) == 2


def test_noisy_import_counters_and_atomic_structural_failures():
    report = ImportReport()
    data = "\n".join(
        [change(2, TEMPERATURE="ERR"), "broken", '"malformed', frame(3) + ",", frame(2), frame(4)]
    )
    records = read_flight(data, report=report)
    assert [r.seconds for r in records] == [2, 3, 2, 4]
    assert (report.skipped, report.repaired, report.delayed) == (2, 1, 1)
    assert report.first_issue.startswith("CSV row 1:")
    player = Player(records)
    player.load_csv(data, "partial")
    before = player.snapshot()
    assert player.report.skipped == before.rejected == 2
    for failure in ("bad", frame(0), frame(6, team="1012"), "TEAM_ID,unexpected"):
        with pytest.raises(ValueError):
            player.load_csv(data + "\n" + failure if failure != "bad" else failure, "broken")
        assert player.label == "partial" and player.snapshot() == before


def test_arrival_order_does_not_rewind_status_or_trail(tmp_path):
    base = Station(Options(output=tmp_path))
    base.connect("SIM")
    try:
        for row in (frame(8), frame(9), frame(8, control="MANUAL", stage="LANDED")):
            base.receive(row)
        state = base.snapshot()
        assert state.flight.delayed == 1 and len(state.flight.trail) == 2
        assert state.flight.latest.serial == 10 and not state.flight.approach
        assert state.status.control == "AUTONOMOUS" and state.status.phase == "ASCENT"
        base.receive(frame(10))
        live = base.snapshot().flight
        assert live.count == 4
        assert [p.timeline for p in live.packets] == [8, 9, 9.25, 10]
        [csv_path] = tmp_path.glob("*/telemetry_data.csv")
        player = Player(read_flight(csv_path.read_text()))
        player.seek(player.finish)
        assert player.snapshot().flight.pose == live.pose
        assert player.snapshot().flight.trail == live.trail
        assert [p.seconds for p in player.packets] == [8, 9, 8, 10]
        base.receive(frame(0))
        assert base.flight.count == 1 and len(list(tmp_path.glob("*/telemetry_data.csv"))) == 2
    finally:
        base.disconnect()


def test_individual_packet_timeline_does_not_change_mission_clocks():
    packets = [decode_line(change(n, MISSION_TIME="00:00:01")) for n in range(8)]
    player = Player(packets)
    assert player.stamps[:4] == [1, 1.25, 1.5, 1.75]
    assert all(a < b for a, b in pairwise(player.stamps))
    for serial in range(1, 9):
        assert player.snapshot().flight.latest.serial == serial
        assert player.snapshot().flight.latest.fields["MISSION_TIME"] == "00:00:01"
        player.step(1)
    for serial in range(8, 0, -1):
        assert player.snapshot().flight.latest.serial == serial
        player.step(-1)
    fraction = Player(
        [decode_line(change(n, MISSION_TIME=t)) for n, t in enumerate([0.01, 0.25, 0.5, 0.75])]
    )
    assert fraction.stamps == [0.01, 0.25, 0.5, 0.75]


def test_landing_data_is_separate_from_the_live_buffer():
    flight = Flight(500)
    for second in range(560):
        flight.add(decode_line(frame(second)))
    data = flight.freeze()
    assert data.packets[0].seconds == 60 and data.latest.seconds == 559
    assert data.approach[-1].seconds == 52 and len(data.trail) == 53
    assert data.approach[-2].fields["STATE"] == "DESCENT"


@pytest.mark.parametrize("ref", ["launch", "sea_level"])
def test_pressure_drives_full_duration_velocity_acceleration_and_fix(ref):
    s = Simulator("1011", ref)
    for command in ("SIM,ENABLE", "CX,ON", "SIM,ACTIVATE"):
        s.write("CMD,1011," + command, 0)
        s.read(0)
    rows = []
    for n, pressure in enumerate(rehearsal_profile()):
        s.write(f"CMD,1011,SIMP,{pressure}", n)
        rows.append(decode_line(s.read(n)[0]))
    assert len(rows) == 156 and rows[-1].fields["STATE"] == "LANDED"
    assert rows[0].values["ALTITUDE"] == pytest.approx(600 if ref == "sea_level" else 0, abs=0.1)
    assert rows[0].values["VELOCITY_Z"] == 0 and rows[0].gps == rows[10].gps
    assert rows[70].gps != rows[75].gps and rows[70].values["VELOCITY_Z"] < -4
    for a, b in pairwise(rows):
        assert b.values["VELOCITY_Z"] == pytest.approx(
            b.values["ALTITUDE"] - a.values["ALTITUDE"], abs=0.011
        )
        assert b.values["ACCEL_Z"] == pytest.approx(
            9.81 + b.values["VELOCITY_Z"] - a.values["VELOCITY_Z"], abs=0.002
        )


def test_select_pressure_file_while_idle_only(tmp_path):
    base = Station(Options(output=tmp_path))
    base.connect("SIM")
    try:
        profile = tmp_path / "measured.txt"
        profile.write_text("CMD,1011,SIMP,93000\n92900\n")

        def set_profile(source):
            return base.dispatch(Request(base.session, "load_profile", (source, "sea_level")))

        assert set_profile(profile)
        assert base.profile == (93000, 92900) and base.link.reference == "sea_level"
        assert not set_profile(tmp_path / "absent") and base.link and base.profile == (93000, 92900)
        assert base.dispatch(Request(base.session, "mode", ("ENABLE",)))
        assert base.dispatch(Request(base.session, "mode", ("ACTIVATE",)))
        assert not set_profile("demo")
        base.pump()
        assert base.snapshot().pressure_locked and not set_profile("rehearsal")
        assert base.dispatch(Request(base.session, "mode", ("DISABLE",)))
        assert set_profile("rehearsal") and len(base.profile) == 156
        assert set_profile("demo") and len(base.profile) == 56
    finally:
        base.disconnect()


@pytest.mark.parametrize(
    "camera,mechanism,stick",
    [("labels", "numeric", "labels"), ("numeric", "labels", "numeric"), ("legacy", "legacy", "numeric")],
)
def test_independent_message_conventions_and_controller_replacement(tmp_path, camera, mechanism, stick):
    cfg = Options(output=tmp_path, mechanism_ids=mechanism, camera_ids=camera, joystick_ids=stick)
    base = Station(cfg)
    base.connect("SIM")
    try:
        for selected in [False, True]:
            for i in (1, 2):
                assert base.dispatch(Request(base.session, "camera", (i,), selected))
                literal = camera == "labels" or camera == "legacy" and selected
                assert base.link.sent[-1] == f"CMD,1011,MEC,CAM:{'CAMERA' if literal else ''}{i}"
            for i, name in enumerate(RELEASES):
                assert base.dispatch(Request(base.session, "release", (i,), selected))
                literal = mechanism == "labels" or mechanism == "legacy" and selected
                assert base.link.sent[-1] == f"CMD,1011,MEC,REL:{name.upper() if literal else i}"
        base.joystick((0, 0, 0), ())
        base.receive("$ MSG:Flight ctrl manual")
        assert base.dispatch(Request(base.session, "forward", (base.forward_epoch,)))
        base.joystick((0, 0, 0), (3,))
        assert base.link.sent[-1] == f"CMD,1011,MEC,REL:{'EGG RELEASE' if stick == 'labels' else '3'}"
        sent = len(base.link.sent)
        base.joystick(None, ())
        base.joystick((1, 0, 0), (3,))
        assert len(base.link.sent) == sent and not base.forward
        journal = base.recorder.folder / "station.csv"
    finally:
        base.disconnect()
    rows = contents(journal)
    assert len([r for r in rows if r["KIND"] == "TX"]) == sent
    assert any(r["KIND"] == "RX" and "manual" in r["TEXT"] for r in rows)


@pytest.mark.parametrize("key", ["camera_ids", "joystick_ids", "pressure_reference"])
def test_invalid_formats_do_not_fall_through_to_defaults(tmp_path, key):
    path = tmp_path / "config.toml"
    path.write_text(f'{key}="invalid"')
    with pytest.raises(ValueError):
        read_options(path)


def test_explicit_legacy_config_selects_its_own_team_profile(tmp_path):
    cfg = tmp_path / "site.toml"
    cfg.write_text('team="5678"\n[modes.day.graph]\nbackground="w"\n')
    media = tmp_path / "media"
    media.mkdir()
    path = media / "team5678_sim_data.txt"
    path.write_text("CMD,5678,SIMP,92104")
    opts = read_options(cfg)
    assert opts.profile == path and opts.pressure_reference == "sea_level"
    assert Station(opts).profile == (92104,)


def test_wayland_native_override_is_scoped_and_headless_stays_blocked(monkeypatch):
    import sys

    runtime = importlib.import_module("flet.app")
    monkeypatch.setattr(sys, "platform", "linux")
    monkeypatch.delenv("DISPLAY", raising=False)
    monkeypatch.delenv("WAYLAND_DISPLAY", raising=False)
    with pytest.raises(RuntimeError), native_backend():
        pass
    monkeypatch.setenv("WAYLAND_DISPLAY", "wayland-1")
    original = runtime.is_linux_server
    with pytest.raises(ValueError, match="test"), native_backend():
        assert not runtime.is_linux_server()
        raise ValueError("test")
    assert runtime.is_linux_server is original
    monkeypatch.setenv("FLET_FORCE_WEB_SERVER", "1")
    with pytest.raises(RuntimeError), native_backend():
        pass
