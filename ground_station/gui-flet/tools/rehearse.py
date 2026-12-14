"""Simulate 30 minutes at 4 Hz on a virtual clock, then replay the exact recording."""

import argparse
import csv
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from desktop.devices import Framer
from desktop.session import Station
from desktop.settings import Options
from desktop.wire import Request
from flight.demo import frame
from flight.model import Player
from flight.telemetry import RECEIVER, read_flight


class SyntheticPort:
    name = "Synthetic"

    def __init__(self, name, baud):
        self.sent = []
        self.framer = Framer()
        self.inbox = bytearray()

    def read(self, now):
        data = bytes(self.inbox)
        self.inbox.clear()
        return list(self.framer.accept(data))

    def write(self, text, now):
        self.sent.append(text)
        self.inbox.extend(b"$ MSG:Accepted\r\n")

    def close(self):
        pass


def rehearse(output, rows=7200, hz=4):
    now = 0
    station = Station(
        Options(output=output),
        clock=lambda: now,
        open_radio=SyntheticPort,
        find_ports=lambda: [("Synthetic", "Loopback")],
    )
    station.refresh()
    station.connect("Synthetic")
    try:
        for op in ("altimeter", "start"):
            if not station.dispatch(Request(station.session, op)):
                raise RuntimeError("Synthetic command was not processed")
            station.pump()
        for index in range(rows):
            now = index / hz
            raw = frame(now).split(",")
            raw[2] = str(index + 1)
            wire = (",".join(raw) + "\r\n").encode("ascii")
            cut = (index * 17) % len(wire)
            station.link.inbox.extend(wire[:cut])
            station.pump()
            station.link.inbox.extend(wire[cut:])
            station.pump()
        state = station.snapshot()
        assert not state.recording_error, state.recording_error
        assert not state.rejected
        assert state.flight.count == rows == state.flight.latest.serial
        assert len(state.flight.packets) == min(rows, 500)
        path = station.recorder.folder / "telemetry_data.csv"
        assert station.dispatch(Request(station.session, "stop"))
    finally:
        station.disconnect()
    with path.open(newline="", encoding="utf-8") as handle:
        reader = csv.DictReader(handle)
        assert tuple(reader.fieldnames) == RECEIVER
        assert [int(r["PACKET_RECV"]) for r in reader if r["TEAM_ID"]] == list(range(1, rows + 1))
    packets = read_flight(path.read_text(encoding="utf-8"))
    assert len(packets) == rows
    player = Player(packets)
    assert len(set(player.stamps)) == rows
    assert player.snapshot().flight.count == 1
    player.seek(player.finish)
    after = player.snapshot()
    assert after.flight.changes == state.flight.changes
    assert [p.values for p in after.flight.packets] == [p.values for p in state.flight.packets]
    assert after.flight.trail == state.flight.trail
    assert after.flight.pose == state.flight.pose
    print(
        f"PASS: virtual {hz} Hz whole-second timestamps, sent={rows}, valid={state.flight.count}, recorded={len(packets)}, "
        f"replayed={after.flight.count}, rejected={state.rejected}, retained={len(after.flight.packets)}"
    )
    print(
        f"PASS: all 35 columns; time, channels, trajectory, pose and phase history agree ({after.status.phase})"
    )
    return path


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, help="Keep the CSV in a new folder under this directory")
    parser.add_argument("--rows", type=int, default=7200)
    parser.add_argument("--hz", type=int, default=4)
    opts = parser.parse_args()
    if not 1 <= opts.rows <= 100000 or not 1 <= opts.hz <= 100:
        parser.error("Choose 1–100000 rows and 1–100 Hz")
    if opts.output:
        print(rehearse(opts.output, opts.rows, opts.hz))
    else:
        with tempfile.TemporaryDirectory() as temp:
            rehearse(Path(temp), opts.rows, opts.hz)
