from datetime import UTC, datetime
from types import SimpleNamespace

import pytest

from desktop.devices import Framer, Radio, Stick, clean_axes
from desktop.wire import encode, load_profile


@pytest.mark.parametrize(
    "action,args,expected",
    [
        ("start", (), "CX,ON"),
        ("stop", (), "CX,OFF"),
        ("ping", (), "TEST"),
        ("reset_processor", (), "RST"),
        ("log", (), "LOG"),
        ("time", ("UTC",), "ST,03:04:05"),
        ("time", ("GPS",), "ST,GPS"),
        ("mode", ("ENABLE",), "SIM,ENABLE"),
        ("mode", ("ACTIVATE",), "SIM,ACTIVATE"),
        ("mode", ("DISABLE",), "SIM,DISABLE"),
        ("pressure", (99998,), "SIMP,99998"),
        ("altimeter", (), "CAL"),
        ("control", ("MANUAL",), "FLIGHT_CTRL,MANUAL"),
        ("control", ("AUTONOMOUS",), "FLIGHT_CTRL,AUTONOMOUS"),
        ("gps", ("-23.12", "135", ".75"), "GPS,-23.12|135.0|0.75"),
        ("servo", (0, 90), "MEC,SERVO:0|90"),
        ("servo", ("1", "-90"), "MEC,SERVO:1|-90"),
        ("servo", (2, 66), "MEC,SERVO:2|66"),
        ("servo", (3, 60), "MEC,SERVO:3|60"),
        ("servo", (4, -55), "MEC,SERVO:4|-55"),
        ("dc", ("-123",), "MEC,DC:-123"),
        ("camera", (1,), "MEC,CAM:1"),
        ("camera", (2,), "MEC,CAM:2"),
        ("camera_status", (), "MEC,CAMERA_STATUS:X"),
        ("release", ("0",), "MEC,REL:0"),
        ("release", (3,), "MEC,REL:3"),
        ("axis", ("ROL", 0.3), "MAN,ROL:0.3"),
        ("axis", ("PIT", -0.5), "MAN,PIT:-0.5"),
        ("axis", ("YAW", 0), "MAN,YAW:0.0"),
        *[("calibrate", (s,), "CAL2," + s) for s in ("ACCE", "GYRO", "MAG", "TOF", "NEXT")],
    ],
)
def test_wire_vocabulary(action, args, expected):
    utc = datetime(2026, 1, 1, 3, 4, 5, tzinfo=UTC)
    assert encode("1919", action, args, utc=utc) == "CMD,1919," + expected


def test_raw_command_and_legacy_dropdown_dialect():
    assert encode("123", "custom", ("ABC,1,hello world",)) == "ABC,1,hello world"
    assert encode("123", "camera", ("2",), ids="labels") == "CMD,123,MEC,CAM:CAMERA2"
    assert encode("123", "release", ("1",), ids="labels") == "CMD,123,MEC,REL:CPL RELEASE"


@pytest.mark.parametrize(
    "op,args",
    [
        ("gps", ("nan", 0, 1)),
        ("gps", (0, -181, 1)),
        ("gps", ("-91", 0, 10)),
        ("gps", (0, 180, 0)),
        ("gps", (0, 0, "inf")),
        ("mode", ("unknown",)),
        ("time", ("BAD",)),
        ("control", ("auto",)),
        ("calibrate", ("ALL",)),
        ("servo", (-1, 3)),
        ("servo", (5, 3)),
        ("servo", (0, -91)),
        ("servo", (4, -56)),
        ("servo", (3, 61)),
        ("servo", (2, "2.5")),
        ("dc", ("",)),
        ("camera", (0,)),
        ("pressure", ("1.5",)),
        ("axis", ("ROL", 1.2)),
        ("axis", ("Z", 0)),
        ("release", (4,)),
        ("custom", ("ABC\rDEF",)),
        ("custom", ("",)),
        ("custom", ("µ",)),
        ("missing", ()),
    ],
)
def test_invalid_commands_raise_before_io(op, args):
    with pytest.raises(ValueError):
        encode("123", op, args)


def test_simulation_file_normalization():
    assert load_profile("# text\n CMD,123,SIMP,101325 \n\n 99998 # Pa\n", "123") == (101325, 99998)
    for row in ("CMD,222,SIMP,123", "CMD,123,OTHER,99", "", "0", "CMD,123,SIMP,abc", "1.5"):
        with pytest.raises(ValueError):
            load_profile(row, "123")


def test_framing_across_fragments_and_recovery():
    reader = Framer(5)
    assert list(reader.accept(b"abc")) == []
    assert list(reader.accept(b"de\r\nhi\n1234")) == ["abcde", "hi"]
    assert list(reader.accept(b"56\roK\n\xff\r")) == [None, "oK", None]
    assert list(reader.accept(b"a\nb\rc\r\n\r\n")) == ["a", "b", "c"]


def test_real_pyserial_loopback():
    import serial

    handle = serial.serial_for_url("loop://", timeout=0)
    radio = Radio("loop", 57600, device=handle)
    try:
        radio.write("CMD,456,TEST", 0)
        assert handle.read(100) == b"CMD,456,TEST\r"
        handle.write(b"ABC,")
        assert radio.read(1) == []
        handle.write(b"DEF\r\nX\nY\r")
        assert radio.read(1) == ["ABC,DEF", "X", "Y"]
    finally:
        radio.close()
    assert not handle.is_open


def test_incomplete_transmission():
    with pytest.raises(OSError):
        Radio("fake", 123, device=SimpleNamespace(write=lambda data: 0)).write("TEST", 0)


def test_joystick_device_add_remove_and_buttons():
    assert clean_axes((0.049, -0.1, 2)) == (0, -0.1, 1)
    with pytest.raises(ValueError):
        clean_axes((1, 2, float("nan")))
    # Inject events instead of ever using the machine's physical controller.
    stick = Stick.__new__(Stick)
    stick.axes = stick.current = None
    devices = [
        SimpleNamespace(
            get_instance_id=lambda: 22, get_numaxes=lambda: 2, get_axis=lambda n: (0.8, -0.5)[n]
        )
    ]
    events = []
    stick.pg = SimpleNamespace(
        JOYDEVICEREMOVED=0,
        JOYBUTTONDOWN=1,
        event=SimpleNamespace(get=lambda: events),
        joystick=SimpleNamespace(get_count=lambda: len(devices), Joystick=lambda i: devices[i]),
    )
    assert stick.sample() == ((0.8, -0.5, 0), [])
    events.extend(SimpleNamespace(type=1, instance_id=22, button=i) for i in range(7))
    assert stick.sample()[1] == [3, 2, 0, 1, 0, 1]
    devices.clear()
    events.append(SimpleNamespace(type=0, instance_id=22))
    devices.append(
        SimpleNamespace(get_instance_id=lambda: 23, get_numaxes=lambda: 3, get_axis=lambda i: 0.25)
    )
    assert stick.sample() == (None, [])
    events.clear()
    assert stick.sample() == ((0.25, 0.25, 0.25), [])
    devices.clear()
    events.append(SimpleNamespace(type=0, instance_id=23))
    assert stick.sample() == (None, [])
