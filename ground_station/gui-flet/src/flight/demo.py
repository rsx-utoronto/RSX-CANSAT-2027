"""Repeatable synthetic 2026 payload. No device calls, recordings or Qt dependencies."""

import math

from .telemetry import decode_line, hms

CENTER = (38.3760167, -79.6078722)


def quaternion(angles):
    r, p, y = [math.radians(a) / 2 for a in angles]
    cr, cp, cy = map(math.cos, (r, p, y))
    sr, sp, sy = map(math.sin, (r, p, y))
    return (
        cr * cp * cy + sr * sp * sy,
        sr * cp * cy - cr * sp * sy,
        cr * sp * cy + sr * cp * sy,
        cr * cp * sy - sr * sp * cy,
    )


def height(t):
    climb = max(0, min(1, (t - 2) / 8))
    landing = max(0, min(1, (t - 42) / 10))
    return 12 * (math.cos(math.pi * landing) - math.cos(math.pi * climb))


def phase(t):
    for end, name in ((2, "LAUNCH_PAD"), (10, "ASCENT"), (42, "APOGEE"), (52, "DESCENT")):
        if t < end:
            return name
    return "LANDED"


def frame(
    t,
    team="1011",
    *,
    pressure_pa=None,
    altitude_m=None,
    stage=None,
    motion=None,
    gps_altitude_m=None,
    mode="F",
    cameras=0,
    control="AUTONOMOUS",
    echo="CX:ON",
    utc_s=43200,
):
    # A small survey loop with analytic horizontal velocity and independent IMU channels.
    u = min(50, max(0, t - 2))
    moving = 2 <= t < 52
    if motion is not None:
        u, vertical_mps, vertical_accel = motion
        moving = stage not in ("LAUNCH_PAD", "LANDED")
    altitude = height(t) if altitude_m is None else altitude_m
    air = pressure_pa if pressure_pa is not None else 101325 * (1 - altitude / 44330) ** 5.255
    omega = math.tau / 50
    east = 96 * math.sin(u * omega) + 1.1 * u
    north = 60 * (1 - math.cos(u * omega)) + 0.54 * u
    lat = CENTER[0] + north / 111200
    lon = CENTER[1] + east / (111200 * math.cos(math.radians(lat)))
    bank = 14 * math.sin(0.31 * u)
    pitch = 8 * math.sin(0.54 * u)
    yaw = 32 * math.sin(u * omega)
    gyros = [4.34 * math.cos(0.31 * u), 4.32 * math.cos(0.54 * u), 32 * omega * math.cos(u * omega)]
    angular = [-(0.31**2) * bank, -(0.54**2) * pitch, -(omega**2) * yaw]
    speed = [
        96 * omega * math.cos(u * omega) + 1.1,
        60 * omega * math.sin(u * omega),
        height(t) - height(t - 1),
    ]
    accel = [
        -96 * omega**2 * math.sin(u * omega),
        60 * omega**2 * math.cos(u * omega),
        9.81 + height(t) - 2 * height(t - 1) + height(t - 2),
    ]
    if not moving:
        gyros = angular = speed = [0.0] * 3
        accel = [0.0, 0.0, 9.81]
    if motion is not None:
        speed = [*speed[:2], vertical_mps]
        accel = [*accel[:2], 9.81 + vertical_accel]
    amps_ma = 365 + 35 * math.sin(0.67 * t) + 91 * cameras.bit_count() + (1250 if moving else 0)
    voltage = 12.45 - 0.004 * min(t, 90) - amps_ma * 0.00015 + 0.018 * math.cos(t)
    columns = [
        team,
        hms(t),
        t + 1,
        mode,
        stage or phase(t),
        round(altitude, 2),
        round(23.5 - 0.0065 * altitude + 0.1 * math.sin(0.16 * t), 2),
        round(air / 1000, 3),
        round(voltage, 3),
        round(amps_ma),
        *(round(v, 3) for v in gyros + angular),
        hms((utc_s + t) % 86400),
        round(598 + altitude if gps_altitude_m is None else gps_altitude_m, 1),
        round(lat, 7),
        round(lon, 7),
        9 + int(2 * math.sin(0.14 * t)),
        echo,
        cameras,
        control,
        *(round(v, 6) for v in quaternion((bank, pitch, yaw))),
        *(round(v, 3) for v in speed + accel),
    ]
    return ",".join(map(str, columns))


def example_flight():
    return [decode_line(frame(i)) for i in range(61)]
