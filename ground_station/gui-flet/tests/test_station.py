"""Run the application dispatcher against controlled serial peers and a virtual clock."""

import csv
from datetime import UTC, datetime
from unittest.mock import patch

import pytest

from desktop.session import Station
from desktop.settings import Options
from desktop.wire import Request
from flight.demo import frame
from flight.telemetry import RECEIVER, read_flight


class Peer:
    def __init__(self, name, baud):
        self.name = name
        self.baud = baud
        self.sent = []
        self.pending = []
        self.closed = False
        self.fail = None

    def read(self, now):
        if self.fail == "read":
            raise OSError("unplugged")
        lines, self.pending = self.pending, []
        return lines

    def write(self, text, now):
        if self.fail == "write":
            raise OSError("not writable")
        self.sent.append(text)

    def close(self):
        self.closed = True


@pytest.fixture
def base(tmp_path):
    b = Station(
        Options(output=tmp_path, team="4321"),
        clock=lambda: b.time,
        open_radio=Peer,
        find_ports=lambda: [("USB0", "Test link")],
    )
    b.time = 0
    b.refresh()
    yield b
    b.disconnect()


def send(base, action, *args):
    return base.dispatch(Request(base.session, action, args))


def connect(base, source="USB0"):
    assert send(base, "connect", source)
    return base.link


def test_open_refresh_close_and_generation_barrier(base):
    assert base.snapshot().ports[-1][0] == "USB0"
    assert not send(base, "connect", "unlisted")
    assert not send(base, "start")
    peer = connect(base)
    assert peer.baud == 57600 and base.session == 1
    assert not send(base, "connect", "SIM")
    stale = Request(base.session, "start")
    assert send(base, "disconnect")
    assert peer.closed and not base.snapshot().connection
    current = connect(base)
    assert not base.dispatch(stale) and not current.sent
    assert base.snapshot().messages[-1].error
    assert send(base, "ping") and current.sent == ["CMD,4321,TEST"]


def test_bad_port_list_and_open_are_recoverable(base):
    def failure(*args):
        raise OSError("No access")

    base.open_radio = failure
    assert not send(base, "connect", "USB0") and not base.link
    base.find_ports = failure
    base.refresh()
    assert len(base.ports) == 1
    assert base.ports[0][0] == "SIM"
    assert base.events[-1].error


@pytest.mark.parametrize("cause", ["write", "read"])
def test_unplug_invalidates_queued_jobs_and_closes_files(base, cause):
    peer = connect(base)
    peer.pending.append(frame(0))
    base.pump()
    session = base.session
    assert base.snapshot().writing
    peer.fail = cause
    if cause == "write":
        assert not send(base, "gps", -36, 114, 92)
    else:
        base.pump()
    assert peer.closed and base.session != session
    assert base.link is None and not base.snapshot().writing and not base.target
    assert base.flight.count == 1


def test_recording_reset_stop_and_new_flight(base, tmp_path):
    peer = connect(base)
    assert send(base, "altimeter")
    peer.pending.append("$ MSG:Launch altitude calibrated to 0.0 m")
    base.pump()
    assert send(base, "start")
    peer.pending.extend([frame(0), frame(1), "$ MSG:ok, done", frame(2)])
    base.pump()
    session = base.snapshot()
    assert session.flight.count == 3 and session.status.calibration == "Calibrated"
    assert session.writing and len(session.responses) == 2
    original = base.recorder.folder / "telemetry_data.csv"
    with original.open(encoding="utf-8", newline="") as f:
        rows = list(csv.DictReader(f))
    assert list(rows[0]) == list(RECEIVER)
    assert rows[-1]["PACKET_RECV"] == "3" and rows[-2]["CMD_ECHO"] == "$ MSG:ok, done"
    assert len(read_flight(original.read_text())) == 3
    assert send(base, "stop") and not base.snapshot().writing
    saved = original.read_bytes()
    base.receive(frame(3))
    assert saved == original.read_bytes() and base.snapshot().stopped
    assert send(base, "start") and base.flight.count == 0
    base.receive(frame(0))
    assert base.recorder.folder != original.parent
    assert send(base, "reset_data") and not base.snapshot().writing
    assert not base.snapshot().flight.packets and not base.snapshot().responses
    assert len(list(tmp_path.glob("*/telemetry_data.csv"))) == 2
    assert saved == original.read_bytes()


def test_bad_lines_and_duplicate_logs(base):
    peer = connect(base)
    peer.pending = [
        "",
        "   ",
        "#info",
        None,
        "bad",
        "$E MSG:Something",
        "$E MSG:Something",
        "$Response",
        frame(4),
    ]
    base.pump()
    s = base.snapshot()
    assert s.flight.count == 1 and s.rejected == 2
    assert len(s.responses) == 2 and s.responses[0].error and s.responses[0].repeats == 2
    assert s.responses[-1].text == "$Response"
    assert s.status.phase == "ASCENT"
    for n in range(510):
        base.note(str(n))
    assert [entry.text for entry in base.snapshot().messages[-510:]] == [str(n) for n in range(510)]
    assert base.events[0].text.startswith("Station ready")


def test_log_file_transfer_excludes_commands_and_telemetry(base):
    peer = connect(base)
    assert send(base, "log")
    base.receive("$LOGFILE:BEGIN")
    base.receive(frame(40))
    assert not send(base, "ping") and not send(base, "reset_data")
    base.receive("$ MSG:SIM_START")
    assert base.profile_index is None and base.snapshot().transfer == 3
    assert not base.flight.count and not base.replies
    base.receive("$LOGFILE:END")
    assert base.transfer is None
    assert send(base, "ping")
    assert peer.sent == ["CMD,4321,LOG", "CMD,4321,TEST"]
    base.receive("$LOGFILE:BEGIN")
    base.receive("second")
    base.receive("$LOGFILE:END")
    log = base.recorder.folder / "flight_logs.txt"
    assert log.read_text().splitlines() == ["$LOGFILE:BEGIN", frame(40), "$ MSG:SIM_START", "$LOGFILE:END"]
    assert (base.recorder.folder / "flight_logs-2.txt").read_text().splitlines()[1] == "second"
    base.receive("$LOGFILE:BEGIN")
    assert send(base, "disconnect")
    assert base.transfer is None and not base.recorder.files


def test_failed_recording_does_not_stop_acquisition(base, tmp_path):
    bad_path = tmp_path / "file"
    bad_path.write_bytes(b"preserve")
    base.cfg.output = bad_path
    peer = connect(base)
    peer.pending = [frame(0), frame(1), "$ MSG:Online {F|ASCENT|MANUAL}"]
    base.pump()
    assert base.snapshot().recording_error and base.snapshot().flight.count == 2
    assert base.link is peer and not peer.closed
    assert bad_path.read_bytes() == b"preserve"
    base.receive("$LOGFILE:BEGIN")
    assert base.transfer and not send(base, "start")
    base.receive("$LOGFILE:END")
    assert base.transfer is None and base.snapshot().messages[-1].error
    base.cfg.output = tmp_path
    send(base, "reset_data")
    base.receive(frame(2))
    assert not base.snapshot().recording_error and base.snapshot().writing


def test_repeated_wall_clock_still_creates_distinct_recordings(base, tmp_path):
    connect(base)
    with patch("desktop.journal.datetime") as fixed:
        fixed.now.return_value = datetime(2026, 1, 1, tzinfo=UTC)
        for t in (15, 12, 3):
            base.receive(frame(t))
            assert base.snapshot().writing and not base.snapshot().recording_error
    base.disconnect()
    recordings = list(tmp_path.glob("*/telemetry_data.csv"))
    assert len(recordings) == 3
    assert sorted(read_flight(p.read_text())[0].seconds for p in recordings) == [3, 12, 15]


def test_new_identity_or_clock_reset_separates_files(base, tmp_path):
    peer = connect(base)
    row = "1000C,10,3,1,F,0,101325,27,7.9,350,0,LAUNCH_PAD,TEST"
    peer.pending = [frame(1), frame(2), frame(0), row]
    base.pump()
    assert base.flight.count == 1 and base.snapshot().flight.latest.container
    assert len(list(tmp_path.glob("*/telemetry_data.csv"))) == 2
    text = next(tmp_path.glob("*/container_telemetry.csv")).read_text()
    assert text.splitlines()[-1] == row and read_flight(text)[0].identity == "1000C"


def test_gps_is_drawn_only_for_successful_tx_and_cleared_on_reset(base):
    assert not send(base, "gps", 1, 2, 3) and base.target is None
    peer = connect(base)
    assert not send(base, "gps", "NaN", 2, 3) and not peer.sent and base.target is None
    assert send(base, "gps", 0, -180, 100)
    assert base.snapshot().target == (0, -180, 100)
    assert send(base, "reset_processor")
    assert base.snapshot().target is None


def test_simp_ack_period_pause_repeat_last_and_stop(base):
    peer = connect(base)
    base.profile = (100000, 99000)
    assert send(base, "mode", "ENABLE")
    assert send(base, "mode", "ACTIVATE")
    base.time = 3
    base.pump()
    assert len(peer.sent) == 2
    base.receive("$E MSG:SIM_START denied")
    assert base.profile_index is None
    base.receive("$ MSG:SIM_START")
    base.time = 3.999
    base.pump()
    assert len(peer.sent) == 2
    base.time = 4
    base.pump()
    assert peer.sent[-1] == "CMD,4321,SIMP,100000"
    base.receive("$LOGFILE:BEGIN")
    base.time = 6
    base.pump()
    assert len(peer.sent) == 3
    base.receive("$LOGFILE:END")
    for instant in (6, 7, 7.2):
        base.time = instant
        base.pump()
    assert len(peer.sent) == 5 and peer.sent[-2:] == ["CMD,4321,SIMP,99000"] * 2
    assert send(base, "mode", "DISABLE")
    base.time = 80
    base.pump()
    assert base.snapshot().pressure_count is None and peer.sent[-1].endswith("SIM,DISABLE")


def test_simp_profile_failure_and_success(tmp_path):
    bad = Station(Options(output=tmp_path, profile=tmp_path / "absent.txt"))
    connect(bad, "SIM")
    assert not send(bad, "mode", "ACTIVATE")
    assert not bad.link.sent
    bad.disconnect()
    path = tmp_path / "p.txt"
    path.write_text("CMD,1011,SIMP,98765\n98764\n")
    good = Station(Options(output=tmp_path, profile=path))
    assert good.profile == (98765, 98764)


def test_manual_forwarding_requires_confirmation_and_feedback(base):
    peer = connect(base)
    assert not send(base, "control", "MANUAL")
    base.joystick((0, 0, 0), (0,))
    assert not send(base, "forward", base.forward_epoch)
    assert send(base, "control", "MANUAL")
    assert not send(base, "forward", base.forward_epoch)
    base.receive("$ MSG:Flight ctrl manual")
    base.joystick((0.4, 0, 0), (0,))
    assert len(peer.sent) == 1 and send(base, "forward", base.forward_epoch)
    base.joystick((0.4, 0.02, 0), (3,))
    assert peer.sent[-4:] == [
        "CMD,4321,MAN,ROL:0.4",
        "CMD,4321,MAN,PIT:0.0",
        "CMD,4321,MAN,YAW:0.0",
        "CMD,4321,MEC,REL:3",
    ]
    base.joystick((0.43, 0, -0.02), ())
    assert len(peer.sent) == 5
    base.joystick((0, 0, 0.15), ())
    assert len(peer.sent) == 7
    assert send(base, "tuning", ".2", "50") and base.sensitivity == 0.2 and base.interval == 0.05
    assert not send(base, "tuning", "-1", 1)
    assert not send(base, "tuning", ".05", "0") and base.sensitivity == 0.2
    base.joystick(None, ())
    assert not base.snapshot().forwarding and not base.snapshot().joystick
    base.joystick((0, 0, 0.5), (1,))
    assert len(peer.sent) == 7
    assert send(base, "forward", base.forward_epoch)
    base.receive(frame(5))  # now autonomous
    assert not base.snapshot().forwarding


@pytest.mark.parametrize("interruption", ["swap", "mode", "transfer", "stop"])
def test_controller_confirmation_cannot_cross_interruptions(base, interruption):
    peer = connect(base)
    base.joystick((0, 0, 0), ())
    base.receive("$ MSG:Flight ctrl manual")
    approval = Request(base.session, "forward", (base.snapshot().forward_epoch,))
    if interruption == "swap":
        base.joystick(None, ())
        base.joystick((0, 0, 0), ())
    elif interruption == "mode":
        base.receive("$ MSG:Flight ctrl autonomous")
        base.receive("$ MSG:Flight ctrl manual")
    elif interruption == "transfer":
        base.receive("$LOGFILE:BEGIN")
        base.receive("$LOGFILE:END")
    else:
        assert send(base, "end_forward")
    assert not base.dispatch(approval) and not base.forward
    assert send(base, "forward", base.snapshot().forward_epoch) and base.forward
    assert send(base, "end_forward") and send(base, "end_forward")
    base.joystick((0.5, 0, 0), (0,))
    assert not base.forward and not peer.sent


def test_simulator_full_lifecycle(base):
    sim = connect(base, "SIM")
    assert not send(base, "start") and not sim.sent
    assert send(base, "altimeter")
    base.pump()
    assert send(base, "start")
    base.pump()
    for i in range(61):
        base.time = i
        base.pump()
    assert base.flight.count == 61 and base.flight.status.phase == "LANDED"
    assert send(base, "camera", "1") and send(base, "camera", "2")
    base.pump()
    assert base.flight.status.cameras == (True, True)
    assert send(base, "custom", "CMD,4321,MEC,CAMERA1:X")
    base.pump()
    assert base.flight.status.cameras == (False, True)
    assert send(base, "log")
    base.pump()
    assert base.transfer
    base.pump()
    assert not base.transfer
    assert len((base.recorder.folder / "flight_logs.txt").read_text().splitlines()) == 63
    assert send(base, "stop")
    base.pump()
    base.time = 100
    base.pump()
    assert base.flight.count == 61 and not base.snapshot().writing
    assert send(base, "reset_processor")
    base.pump()
    assert base.flight.status.phase == "IDLE" and not sim.calibrated


def test_pressure_reply_cannot_resume_an_old_session(base):
    peer = connect(base)
    assert send(base, "mode", "ACTIVATE")
    assert send(base, "stop")
    base.receive("$ MSG:SIM_START")
    assert base.next_pressure is None
    assert send(base, "mode", "ACTIVATE")
    base.receive("$ MSG:SIM_START")
    base.time = 1
    base.pump()
    assert peer.sent[-1].startswith("CMD,4321,SIMP,")
    assert send(base, "mode", "DISABLE")
    base.receive("$ MSG:SIM_START")
    assert base.next_pressure is None


def test_simulator_can_start_in_pressure_mode_and_wait_on_the_pad(base):
    sim = connect(base, "SIM")
    base.profile = (100000,) * 12 + (99700, 99800, 100000)
    assert send(base, "mode", "ENABLE") and sim.ready and not sim.calibrated
    base.pump()
    assert send(base, "start")
    base.pump()
    for t in range(10):
        base.time = t
        base.pump()
        assert sim.state == "LAUNCH_PAD"
    assert send(base, "mode", "ACTIVATE")
    base.pump()
    for t in range(10, 26):
        base.time = t
        base.pump()
        if t <= 22:
            assert sim.state == "LAUNCH_PAD"
    assert [s for _, s in base.flight.changes] == ["LAUNCH_PAD", "ASCENT", "DESCENT", "LANDED"]
    assert send(base, "stop") and sim.state == "IDLE"
    assert send(base, "mode", "DISABLE") and not sim.ready


def test_simulated_pressure_and_sensor_commands(base):
    sim = connect(base, "SIM")
    for op, args in [
        ("altimeter", ()),
        ("start", ()),
        ("mode", ("ENABLE",)),
        ("mode", ("ACTIVATE",)),
        ("calibrate", ("ACCE",)),
        ("time", ("GPS",)),
        ("dc", (0,)),
        ("servo", (1, 4)),
        ("camera_status", ()),
    ]:
        assert send(base, op, *args)
        base.pump()
    for t in range(15):
        base.time = t
        base.pump()
    assert sim.pressure == base.profile[13]
    assert base.flight.status.mode == "S"
    assert base.flight.freeze().latest.values["ALTITUDE"] == pytest.approx(24, abs=0.2)
    assert send(base, "mode", "DISABLE")
    base.pump()
    assert sim.pressure is None and base.profile_index is None
