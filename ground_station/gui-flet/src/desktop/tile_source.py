"""Bounded preflight operations. Not imported by either flight dashboard."""

import re
import time
from collections import Counter
from pathlib import Path
from urllib.parse import urlsplit
from urllib.request import Request, urlopen

from flight.geo import IMAGE_SUFFIXES, MAX_TILE_BYTES, TILE, project

MAX_TILES = 50_000
FORMATS = {
    "simple": "URLs",
    "with_paths": "URLs + paths",
    "fdm_list": "FDM list",
    "idm_batch": "IDM list",
    "idm_cmd": "IDM commands",
}


def extent(bounds, zoom):
    """Inclusive XYZ rectangle covering south, west, north, east."""
    if not bounds:
        return 0, 0, 2**zoom - 1, 2**zoom - 1
    s, w, n, e = bounds
    if not (-90 <= s <= n <= 90 and -180 <= w <= e <= 180):
        raise ValueError("Use south <= north and west <= east within valid lat/lon ranges")
    ax, ay = project((n, w), zoom)
    bx, by = project((s, e), zoom)
    return tuple(max(0, min(2**zoom - 1, int(x // TILE))) for x in (ax, ay, bx, by))


def coverage(bounds, zooms):
    if not bounds or not 1 <= zooms[0] <= zooms[1] <= 20:
        raise ValueError("Choose bounds and zoom levels from 1 to 20")
    count = 0
    levels = {}
    for z in range(zooms[0], zooms[1] + 1):
        rect = levels[z] = extent(bounds, z)
        count += (rect[2] - rect[0] + 1) * (rect[3] - rect[1] + 1)
    return levels, count


def coordinates(bounds, zooms):
    levels, count = coverage(bounds, zooms)
    if count > MAX_TILES:
        raise ValueError(f"{count:,} tiles exceeds the {MAX_TILES:,} tile limit. Narrow the area or zooms.")
    for z, (left, top, right, bottom) in levels.items():
        for x in range(left, right + 1):
            for y in range(top, bottom + 1):
                yield z, x, y


def tile_url(template, coord):
    if not template or not all(v in template for v in ("{z}", "{x}", "{y}")):
        raise ValueError("Enter a provider template containing {z}, {x}, and {y}")
    url = template
    for key, n in zip(("{z}", "{x}", "{y}"), coord):
        url = url.replace(key, str(n))
    parts = urlsplit(url)
    if (
        parts.scheme not in ("http", "https")
        or not parts.hostname
        or parts.username
        or parts.password
        or any(c in url for c in "{}\r\n\t ")
        or "{" in urlsplit(template).netloc
    ):
        raise ValueError("Choose a fixed HTTP(S) tile host and plain XYZ placeholders")
    return url


def url_list(template, bounds, zooms, style="simple"):
    """Export local paths relative to the selected XYZ cache."""
    if style not in FORMATS:
        raise ValueError("Select a URL export format")
    lines = []
    if style == "idm_cmd":
        lines.extend(
            (
                "@echo off",
                "setlocal DisableDelayedExpansion",
                "rem Run from your cache folder with IDMan.exe on PATH.",
            )
        )
    columns = set()
    for z, x, y in coordinates(bounds, zooms):
        url = tile_url(template, (z, x, y))
        suffix = Path(urlsplit(url).path).suffix.lower()
        if suffix not in IMAGE_SUFFIXES:
            suffix = ".jpg"
        path = f"{z}/{x}/{y}{suffix}"
        if style == "with_paths":
            lines.append(f"{url}\t{path}")
        elif style == "fdm_list":
            lines.extend((url, "# Save as: " + path))
        elif style == "idm_batch":
            lines.extend(("<", url, f"file={z}_{x}_{y}{suffix}", ">"))
        elif style == "idm_cmd":
            if not re.fullmatch(r"[A-Za-z0-9._~:/?&=+,%@-]+", url):
                raise ValueError("This URL cannot be represented in a batch file. Use a URL list.")
            column = f"{z}\\{x}"
            if column not in columns:
                columns.add(column)
                lines.append(f'if not exist "{column}" mkdir "{column}"')
            escaped = url.replace("%", "%%")
            lines.append(f'IDMan.exe /d "{escaped}" /p "%CD%\\{column}" /f "{y}{suffix}" /a /n')
        else:
            lines.append(url)
    if style == "idm_cmd":
        lines.extend(("IDMan.exe /s", "endlocal"))
    sep = "\r\n" if style == "idm_cmd" else "\n"
    return (sep.join(lines) + sep).encode("utf-8")


def image_type(data):
    if data.startswith(b"\x89PNG\r\n\x1a\n"):
        return ".png"
    if data.startswith(b"\xff\xd8\xff"):
        return ".jpg"
    if data.startswith(b"RIFF") and data[8:12] == b"WEBP":
        return ".webp"
    raise ValueError("Expected a PNG, JPEG or WebP response")


def _store(root, coord, url, fetch):
    z, x, y = coord
    col = root / str(z) / str(x)
    if col.parent.is_symlink() or col.is_symlink() or not col.resolve().is_relative_to(root):
        raise ValueError("Choose a cache without linked subdirectories")
    for ext in IMAGE_SUFFIXES:
        previous = col / f"{y}{ext}"
        if previous.is_symlink():
            raise ValueError("Linked tile in cache")
        if previous.is_file() and previous.stat().st_size:
            return "cached"
    req = Request(url, headers={"User-Agent": "RSX-Flightdesk/0.2 (offline tile preparation)"})
    with fetch(req, timeout=15) as response:
        data = response.read(MAX_TILE_BYTES + 1)
    if len(data) > MAX_TILE_BYTES:
        raise ValueError("Tile exceeds 4 MiB")
    path = col / f"{y}{image_type(data)}"
    col.mkdir(exist_ok=True, parents=True)
    with path.open("xb") as handle:
        try:
            handle.write(data)
            handle.flush()
        except OSError:
            handle.close()
            path.unlink(missing_ok=True)
            raise
    return "saved"


def download(
    directory, template, bounds, zooms, credit, *, interval=0.5, progress=None, stop=None, fetch=urlopen
):
    """One request at a time, no retries on a rate-limit or access failure."""
    root = Path(directory).resolve()
    tile_url(template, (0, 0, 0))
    _, count = coverage(bounds, zooms)
    if count > MAX_TILES:
        raise ValueError(f"Select at most {MAX_TILES:,} tiles")
    if not 0.1 <= interval <= 3600:
        raise ValueError("Request interval must be 0.1 to 3600 s")
    if not credit or not credit.strip():
        raise ValueError("Enter the provider attribution before downloading")
    root.mkdir(exist_ok=True, parents=True)
    attribution = root / "attribution.txt"
    if attribution.is_symlink():
        raise ValueError("Linked attribution file")
    if attribution.exists():
        if attribution.read_text(encoding="utf-8-sig").strip() != credit.strip():
            raise ValueError("Different attribution already exists. Choose an empty cache.")
    else:
        with attribution.open("x", encoding="utf-8") as stream:
            stream.write(credit.strip() + "\n")
    totals = Counter()
    next_time = 0

    def rate_limited(req, timeout):
        nonlocal next_time
        delay = max(0, next_time - time.monotonic())
        if stop is not None:
            if stop.wait(delay):
                raise InterruptedError()
        else:
            time.sleep(delay)
        next_time = time.monotonic() + interval
        return fetch(req, timeout=timeout)

    for i, coord in enumerate(coordinates(bounds, zooms), 1):
        if stop is not None and stop.is_set():
            break
        try:
            result = _store(root, coord, tile_url(template, coord), rate_limited)
        except InterruptedError:
            if stop is not None and stop.is_set():
                break
            raise
        except OSError as exc:
            if getattr(exc, "code", None) not in (404, 410):
                raise
            result = "unavailable"
        totals[result] += 1
        if progress:
            progress(i, count, totals.copy())
    return totals
