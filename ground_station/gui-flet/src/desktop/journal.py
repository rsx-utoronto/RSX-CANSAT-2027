"""Append-only session files. One failure must never stop packet acquisition."""

import csv
import tempfile
from datetime import UTC, datetime
from pathlib import Path

from flight.telemetry import CONTAINER, RECEIVER


class Journal:
    def __init__(self, root):
        self.root = Path(root)
        self.folder = None
        self.files = {}
        self.error = ""
        self.download = None

    def probe(self):
        """Warn before a flight without reserving/truncating a recording."""
        self.root.mkdir(parents=True, exist_ok=True)
        with tempfile.TemporaryFile(dir=self.root) as stream:
            stream.write(b"RSX")
            stream.flush()

    @property
    def recording(self):
        return any(
            name in {"telemetry_data.csv", "container_telemetry.csv"} and not stream.closed
            for name, stream in self.files.items()
        )

    def _file(self, name, header=None):
        if name not in self.files:
            if self.folder is None:
                # A clock reset and a source change can occur in one serial
                # read, before the wall clock ticks. Reserve each folder atomically.
                self.root.mkdir(parents=True, exist_ok=True)
                stamp = datetime.now(UTC).strftime("%Y%m%d-%H%M%S-%fZ")
                self.folder = Path(tempfile.mkdtemp(prefix=stamp + "-", dir=self.root))
            stream = (self.folder / name).open("x", encoding="utf-8", newline="")
            self.files[name] = stream
            if header:
                csv.writer(stream).writerow(header)
        return self.files[name]

    def activity(self, kind, text, error=False):
        stream = self._file("station.csv", ("UTC", "KIND", "ERROR", "TEXT"))
        csv.writer(stream).writerow((datetime.now(UTC).isoformat(), kind, int(error), text))
        stream.flush()

    def problem(self, kind, reason, original):
        stream = self._file("rejected_input.csv", ("UTC", "KIND", "REASON", "RAW"))
        if isinstance(original, bytes):
            original = repr(original)
        csv.writer(stream).writerow((datetime.now(UTC).isoformat(), kind, reason, original))
        stream.flush()

    def packet(self, packet, received, original):
        if packet.container:
            f = self._file("container_telemetry.csv", CONTAINER)
            if packet.repaired:
                csv.writer(f).writerow(packet.csv_row(received))
            else:
                f.write(original + "\n")
        else:
            f = self._file("telemetry_data.csv", RECEIVER)
            csv.writer(f).writerow(packet.csv_row(received))
        f.flush()

    def response(self, message):
        f = self._file("telemetry_data.csv", RECEIVER)
        row = [""] * len(RECEIVER)
        row[RECEIVER.index("CMD_ECHO")] = message
        csv.writer(f).writerow(row)
        f.flush()

    def line(self, line):
        if self.download is None:
            index = 1
            name = "flight_logs.txt"
            while self.folder and (self.folder / name).exists():
                index += 1
                name = f"flight_logs-{index}.txt"
            self.download = self._file(name)
        self.download.write(line + "\n")
        self.download.flush()

    def finish(self):
        if self.download:
            file, self.download = self.download, None
            file.close()
            self.files.pop(Path(file.name).name, None)

    def close(self, *, keep_activity=False):
        self.download = None
        failures = []
        for name, f in tuple(self.files.items()):
            if keep_activity and name == "station.csv":
                continue
            self.files.pop(name)
            try:
                f.close()
            except OSError as exc:
                failures.append(str(exc))
        if failures:
            raise OSError("; ".join(failures))
