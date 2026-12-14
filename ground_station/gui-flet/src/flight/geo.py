"""XYZ slippy map math and offline tile sources shared by the dashboard and replay."""

import io
import math
import re
import zipfile
import zlib
from functools import lru_cache
from pathlib import Path

TILE = 256
MAX_LAT = math.degrees(math.atan(math.sinh(math.pi)))
MAX_TILE_BYTES = 4 * 1024**2
IMAGE_SUFFIXES = (".jpg", ".jpeg", ".png", ".webp")


def project(point, zoom):
    lat, lon = point
    side = TILE * (2**zoom)
    latitude = math.radians(min(MAX_LAT, max(-MAX_LAT, lat)))
    return side * (lon + 180) / 360, side * (1 - math.asinh(math.tan(latitude)) / math.pi) / 2


def inverse(x, y, zoom):
    side = TILE * (2**zoom)
    lat = math.degrees(math.atan(math.sinh(math.pi * (1 - 2 * min(1, max(0, y / side))))))
    return lat, x % side * 360 / side - 180


def resolution(lat, zoom):
    return 40075016.6856 * math.cos(math.radians(min(MAX_LAT, max(-MAX_LAT, lat)))) / (TILE * 2**zoom)


class Viewport:
    def __init__(self, center, zoom):
        self.center = center
        self.zoom = zoom
        self.tracking = True
        self.resume_after = None

    def local(self, geo, w, h):
        x, y = project(geo, self.zoom)
        cx, cy = project(self.center, self.zoom)
        side = TILE * (2**self.zoom)
        return w / 2 + (x - cx + side / 2) % side - side / 2, h / 2 + y - cy

    def pan(self, dx, dy):
        x, y = project(self.center, self.zoom)
        self.center = inverse(x - dx, y - dy, self.zoom)
        self.tracking = False
        self.resume_after = None

    def fit_circle(self, target, w, h, *, until=None):
        self.resume_after = until
        self.center = target[:2]
        self.tracking = False
        self.zoom = 1
        for z in range(20, 0, -1):
            if target[2] / resolution(target[0], z) <= min(w, h) * 0.37:
                self.zoom = z
                break

    def follow(self, fixes, point):
        if self.resume_after is not None and self.resume_after != fixes:
            self.tracking = True
            self.resume_after = None
        if self.tracking:
            self.center = point

    def tiles(self, w, h):
        cx, cy = project(self.center, self.zoom)
        left, top = round(cx - w / 2), round(cy - h / 2)
        count = 2**self.zoom
        for tx in range(left // TILE, (left + w) // TILE + 1):
            for ty in range(max(0, top // TILE), min(count, (top + h) // TILE + 1)):
                yield (self.zoom, tx % count, ty), tx * TILE - left, ty * TILE - top


class DirectoryTiles:
    def __init__(self, directory):
        self.path = Path(directory)
        self.attribution = ""
        try:
            with (self.path / "attribution.txt").open(encoding="utf-8-sig") as f:
                self.attribution = " ".join(f.read(240).split())
        except (OSError, UnicodeError):
            pass
        self.get = lru_cache(64)(self._read)

    def _read(self, z, x, y):
        base = self.path / str(z) / str(x) / str(y)
        for extension in IMAGE_SUFFIXES:
            file = base.with_suffix(extension)
            try:
                if file.is_file() and file.stat().st_size <= MAX_TILE_BYTES:
                    return file.read_bytes()
            except OSError:
                continue
        return None

    def check(self, ranges):
        missing = 0
        total = 0
        if not self.path.is_dir():
            return "No offline tiles · coordinate grid active"
        for z, (lo, hi) in ranges.items():
            for x in range(lo, hi):
                total += 1
                col = self.path / str(z) / str(x)
                try:
                    if not any(
                        p.is_file()
                        and p.suffix.lower() in IMAGE_SUFFIXES
                        and 0 < p.stat().st_size <= MAX_TILE_BYTES
                        for p in col.iterdir()
                    ):
                        missing += 1
                except OSError:
                    missing += 1
        if missing:
            return f"Offline map: {missing} of {total} tile columns missing or empty"
        return ""


class ArchiveTiles:
    """Read in memory; never extract arbitrary file names to the user's disk."""

    def __init__(self, data):
        if len(data) > 128 * 1024**2:
            raise ValueError("Choose an XYZ archive under 128 MiB")
        self.archive = zipfile.ZipFile(io.BytesIO(data))
        self.index = {}
        self.attribution = ""
        for info in self.archive.infolist():
            if (
                info.filename == "attribution.txt"
                and info.file_size <= 1024
                and info.compress_type in (zipfile.ZIP_STORED, zipfile.ZIP_DEFLATED)
                and not info.flag_bits & 1
            ):
                try:
                    title = self.archive.read(info).decode("utf-8-sig", errors="replace")
                except (EOFError, zlib.error) as exc:
                    raise ValueError("Damaged attribution file in XYZ archive") from exc
                self.attribution = " ".join(title[:240].split())
            match = re.search(
                r"(?:^|/)(\d{1,2})/(\d{1,8})/(\d{1,8})\.(?:jpe?g|png|webp)$", info.filename, re.IGNORECASE
            )
            if (
                match
                and 0 < info.file_size <= MAX_TILE_BYTES
                and not info.flag_bits & 1
                and info.compress_type in (zipfile.ZIP_STORED, zipfile.ZIP_DEFLATED)
            ):
                self.index[tuple(map(int, match.groups()))] = info
        if not self.index:
            raise ValueError("Expected a ZIP with z/x/y.jpg or .png tiles")
        self.get = lru_cache(32)(self._read)

    def check(self, ranges):
        columns = {(z, x) for z, x, _ in self.index}
        expected = {(z, x) for z, (lo, hi) in ranges.items() for x in range(lo, hi)}
        missing = expected - columns
        if missing:
            return f"Offline map: {len(missing)} of {len(expected)} tile columns missing or empty"
        return ""

    def _read(self, z, x, y):
        info = self.index.get((z, x, y))
        if info:
            try:
                return self.archive.read(info)
            except (RuntimeError, OSError, ValueError, zipfile.BadZipFile, EOFError, zlib.error):
                pass
        return None
