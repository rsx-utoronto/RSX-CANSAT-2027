"""Contract tests with fresh telemetry, not recordings shipped with another GUI."""

import csv
import io
import math

import pytest

from flight.demo import example_flight, frame, height, quaternion
from flight.model import Flight, Player, Screen, Status, attitude, gps_delta
from flight.telemetry import (
    ANGULAR,
    CONTAINER,
    GYRO,
    PREFIX,
    QUAT,
    RADIO,
    RECEIVER,
    VELOCITY,
    XYZ,
    decode,
    decode_line,
    hms,
    mission_seconds,
    read_flight,
)

# Deliberately distinct axis values make an off-by-one channel obvious.
SAMPLE = (
    "2222,01:02:03.25,87,S,DESCENT,104.25,23.875,97.004,8.1,423,"
    "1,2,3,-4,-5,-6,11:58:13,132.25,40.1,-71.2,11,STGPS,2,"
    "MANUAL,0.5,0.5,0.5,0.5,11,12,13,21,22,23"
)
BOX = "9000C,27,12,4,F,127.1,99999,31.0,7.3,890,CLOSED,ASCENT,CAL"


def test_schema_and_physical_units():
    pkt = decode_line(SAMPLE)
    assert len(PREFIX) == 23 and len(RADIO) == 34 and len(RECEIVER) == 35
    assert (pkt.seconds, pkt.identity, pkt.serial) == (3723.25, "2222", 87)
    assert pkt.gps == (40.1, -71.2)
    assert pkt.values["PRESSURE"] == pytest.approx(97004)
    assert pkt.values["VOLTAGE"] == 8.1 and pkt.values["CURRENT"] == 423
    assert pkt.vector(GYRO) == (1, 2, 3)
    assert pkt.vector(ANGULAR) == (-4, -5, -6)
    assert pkt.vector(QUAT) == (0.5,) * 4
    assert pkt.vector(VELOCITY) == (11, 12, 13)
    assert pkt.vector(XYZ) == (21, 22, 23)
    saved = pkt.csv_row(56)
    assert saved[21:25] == ["STGPS", "2", "56", "MANUAL"]
    assert decode(saved).values == pkt.values
    assert decode(saved).csv_row(56) == saved
    assert Status().with_packet(pkt).cameras == (False, True)


@pytest.mark.parametrize("length", [23, 24, 28, 31, 34])
def test_optional_tail_fields_are_not_shifted(length):
    pkt = decode(SAMPLE.split(",")[:length])
    assert pkt.fields.get("FLIGHT_CTRL") == ("MANUAL" if length > 23 else None)
    assert bool(pkt.vector(QUAT)) == (length >= 28)
    assert bool(pkt.vector(VELOCITY)) == (length >= 31)
    assert bool(pkt.vector(XYZ)) == (length >= 34)
    assert decode(pkt.csv_row(99)).values == pkt.values


def test_container_keeps_its_own_units_and_missing_channels():
    pkt = decode_line(BOX)
    assert pkt.container
    assert pkt.values["PRESSURE"] == 99999
    assert pkt.values["TEMPERATURE"] == 31 and pkt.values["CURRENT"] == 890
    assert pkt.values["VOLTAGE"] == 7.3
    assert pkt.vector(QUAT) is None and pkt.gps is None
    assert ",".join(pkt.csv_row(5)) == BOX
    assert read_flight(",".join(CONTAINER) + "\n" + BOX)[0] == pkt


@pytest.mark.parametrize(
    "text",
    [
        "1,2,3",
        "",
        BOX.replace("9000C", "9000P"),
        SAMPLE.replace("97.004", "-inf"),
        SAMPLE.replace("104.25", "NaN"),
        SAMPLE.replace("87,", "abc,"),
        SAMPLE.replace("STGPS,2", "STGPS,xyz"),
        SAMPLE.replace("01:02:03.25", "01:60:00"),
        SAMPLE.replace("23.875", "1e400"),
        SAMPLE + ",,,",
        "," * 100,
    ],
)
def test_malformed_rows_do_not_reach_plots(text):
    with pytest.raises(ValueError):
        decode_line(text)


def test_missing_numeric_field_stays_missing_not_zero():
    sample = decode_line(SAMPLE.replace(",423,", ",,").replace("40.1,-71.2", "200,0"))
    assert sample.values["CURRENT"] is None and sample.values["VOLTAGE"] == 8.1
    assert sample.gps is None and sample.vector(XYZ) == (21, 22, 23)


@pytest.mark.parametrize("text", ["00:00:60", "-1", "-1:00:01", "nan", "inf", "99:99:99", "", "1e20"])
def test_invalid_time(text):
    with pytest.raises(ValueError):
        mission_seconds(text)


def test_elapsed_clock_is_not_a_time_of_day():
    assert hms(90000.99) == "25:00:00"
    assert mission_seconds("130:30:02.5") == 469802.5


def test_csv_headers_bom_responses_and_bad_rows():
    s = io.StringIO()
    w = csv.writer(s)
    w.writerow(RECEIVER)
    w.writerow([""] * 21 + ["$ MSG:With, comma"] + [""] * 13)
    w.writerow(decode_line(SAMPLE).csv_row(1))
    text = "\ufeff" + s.getvalue() + "\n#comment\n$ MSG:Booted\n"
    assert len(read_flight(text)) == 1
    with pytest.raises(ValueError, match="row 7"):
        read_flight(text + "1,wrong\n")
    with pytest.raises(ValueError, match="Invalid CSV"):
        read_flight('"unclosed')
    with pytest.raises(ValueError, match="No telemetry"):
        read_flight(",,\n$ MSG:Booted")


def test_response_status_without_samples():
    flight = Flight()
    flight.reply("$ MSG:Ready {S|LAUNCH_PAD}")
    assert flight.status.mode == "S" and flight.status.phase == "LAUNCH_PAD"
    flight.reply("$ MSG:OK{F|ASCENT|MANUAL}")
    assert flight.status.mode == "F" and flight.status.control == "MANUAL"
    flight.reply("$ MSG:CAMERA1 ON; CAMERA2 OFF")
    assert flight.status.cameras == (True, False)
    flight.reply("$ MSG:Flight ctrl auto")
    assert flight.status.control == "AUTONOMOUS"
    flight.reply("$ MSG:Launch altitude calibrated to 44 m")
    last = flight.status
    assert last.calibration == "Calibrated"
    flight.reply("$E MSG:Not switching {S|LANDED|MANUAL}")
    assert flight.status == last
    assert not flight.freeze().packets and not flight.freeze().count


def test_named_short_recording_does_not_treat_receive_count_as_control_mode():
    values = SAMPLE.split(",")
    old = ",".join(PREFIX) + ",PACKET_RECV\n" + ",".join(values[:23]) + ",17"
    pkt = read_flight(old)[0]
    assert pkt.fields["PACKET_RECV"] == "17" and not pkt.fields["FLIGHT_CTRL"]
    assert decode(values[:22]).fields["CMD_ECHO"] == "STGPS"
    with pytest.raises(ValueError, match="column names"):
        read_flight(old.replace("ALTITUDE,", "ALTITUDE_WRONG,"))
    with pytest.raises(ValueError, match="header"):
        read_flight(old + ",extra")


def test_generation_frozen_slices_and_flight_history():
    f = Flight(5)
    samples = example_flight()
    f.add(samples[0])
    initial = f.freeze()
    assert f.freeze() is initial
    for packet in samples[1:]:
        f.add(packet)
    snapshot = f.freeze()
    assert initial.count == 1 and snapshot.count == 61 and len(snapshot.packets) == 5
    assert snapshot.latest.fields["STATE"] == "LANDED"
    assert len(snapshot.trail) == 53
    assert [val for _, val in snapshot.changes] == ["LAUNCH_PAD", "ASCENT", "APOGEE", "DESCENT", "LANDED"]
    with pytest.raises(ValueError):
        f.add(samples[0])
    assert f.needs_reset(decode_line(BOX))


@pytest.mark.parametrize("angles", [(0, 0, 0), (-34, 24, 290), (62, -74, 113), (0, 87, 90)])
def test_heading_roundtrip_and_normalization(angles):
    assert attitude(tuple(3 * n for n in quaternion(angles))) == pytest.approx(angles, abs=1e-7)
    assert attitude((0, 0, 0, 0)) is None


def test_pose_velocity_and_gyro_fallback():
    samples = example_flight()
    f = Flight()
    f.add(samples[2])
    assert f.pose.speed_source == "Telemetry" and f.pose.speed == samples[2].vector(VELOCITY)
    f.add(samples[3])
    assert f.pose.speed_source == "GPS"
    assert f.pose.accel == samples[3].vector(XYZ)
    assert f.pose.integrated == pytest.approx(samples[3].vector(GYRO))
    assert f.pose.yaw_rate == samples[3].values["GYRO_Y"]
    assert gps_delta(samples[3], samples[3]) is None
    a = decode_line(SAMPLE.replace("40.1,-71.2", "0,179.9999"))
    b = decode_line(SAMPLE.replace("40.1,-71.2", "0,-179.9999").replace("03.25", "04.25"))
    assert gps_delta(a, b) == pytest.approx((22.239, 0, 0), abs=0.01)


def test_player_seek_restart_and_atomic_import():
    p = Player(example_flight(), capacity=7)
    initial = p.snapshot()
    assert initial.flight.count == 1 and initial.replay and not p.running
    p.rate = 2
    p.toggle()
    p.elapse(23)
    assert p.position == 46 and p.flight.status.phase == "DESCENT"
    p.seek(5)
    assert not p.running and p.flight.status.phase == "ASCENT" and p.snapshot().flight.count == 6
    assert p.snapshot().generation == initial.generation
    before = p.snapshot()
    for bad in (frame(2) + "\n" + frame(1), frame(1) + "\n" + BOX, "nonsense", ""):
        with pytest.raises(ValueError):
            p.load_csv(bad, "broken")
        assert p.snapshot() == before and p.label == "Demo"
    p.toggle()
    p.elapse(100)
    assert p.position == p.finish and not p.running
    p.toggle()
    assert p.position == p.start and p.running
    p.load_csv(SAMPLE, "other")
    assert p.position == p.start == p.finish and not p.running
    p.toggle()
    p.elapse(1)
    assert not p.running and p.snapshot().flight.count == 1


def test_duplicate_timestamps_and_health():
    p = Player(read_flight(frame(3) + "\n" + frame(3) + "\n" + frame(5)))
    assert p.snapshot().flight.count == 1
    p.step(1)
    assert p.snapshot().flight.count == 2 and p.position == 3.25
    assert p.snapshot().signal(1, 2) == ("Read only", False)
    assert Screen().signal(1, 2)[1]
    assert Screen(connection="SIM").signal(1, 2) == ("Waiting", False)
    live = Screen(connection="COM", last_rx=1)
    assert not live.signal(1.5, 2)[1] and live.signal(3, 2)[1]
    assert Screen(connection="COM", stopped=True).signal(5, 2) == ("Stopped", False)


def test_synthetic_reference_is_continuous_and_bounded():
    data = example_flight()
    assert len(data) == 61 and max(p.values["ALTITUDE"] for p in data) == 24
    assert height(10) == height(40) == 24
    assert all(abs(math.hypot(*p.vector(QUAT)) - 1) < 1e-5 for p in data)
    assert all(p.serial == p.seconds + 1 for p in data)
