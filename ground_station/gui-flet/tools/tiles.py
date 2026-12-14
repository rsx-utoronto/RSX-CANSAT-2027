"""Select, prepare, audit and package an offline XYZ cache before a flight."""

import argparse
import sys
import zipfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from desktop.tile_source import FORMATS, coverage, download, extent, url_list
from flight.geo import IMAGE_SUFFIXES, MAX_TILE_BYTES, DirectoryTiles


def audit(root, zooms=(1, 20), bounds=None):
    if not root.is_dir():
        raise ValueError("Supply an existing XYZ directory (z/x/y.jpg, .png or .webp)")
    low, high = zooms
    if not 1 <= low <= high <= 20:
        raise ValueError("Choose zooms between 1 and 20")
    selected = {}
    missing = 0
    for z in range(low, high + 1):
        west, north, east, south = extent(bounds, z)
        layer = root / str(z)
        count = 0
        if layer.is_dir() and not layer.is_symlink():
            for column in sorted(layer.iterdir()):
                if (
                    not column.is_dir()
                    or column.is_symlink()
                    or not column.name.isdecimal()
                    or not west <= int(column.name) <= east
                ):
                    continue
                for image in sorted(column.iterdir()):
                    if (
                        not image.is_file()
                        or image.is_symlink()
                        or image.suffix.lower() not in IMAGE_SUFFIXES
                        or not image.stem.isdecimal()
                        or not north <= int(image.stem) <= south
                        or not 0 < image.stat().st_size <= MAX_TILE_BYTES
                    ):
                        continue
                    key = z, int(column.name), int(image.stem)
                    if key not in selected:
                        selected[key] = image
                        count += 1
        if bounds:
            total = (east - west + 1) * (south - north + 1)
            missing += total - count
            print(f"z{z}: {count}/{total} tiles; x={west}..{east}, y={north}..{south}")
        elif count:
            print(f"z{z}: {count} tiles")
    return selected, missing


def package(selected, output, credit):
    if not selected:
        raise ValueError("No matching tiles")
    if sum(image.stat().st_size + 160 for image in selected.values()) + 2048 > 128 * 1024**2:
        raise ValueError("Narrow the coverage or zooms to fit the 128 MiB browser limit")
    output.parent.mkdir(parents=True, exist_ok=True)
    with zipfile.ZipFile(output, mode="x", compression=zipfile.ZIP_STORED) as bundle:
        if credit:
            bundle.writestr("attribution.txt", credit)
        for (z, x, y), image in selected.items():
            bundle.write(image, arcname=f"{z}/{x}/{y}{image.suffix.lower()}")
    with zipfile.ZipFile(output) as bundle:
        if bundle.testzip() is not None:
            raise ValueError("Archive verification failed")
    print(f"Wrote {len(selected)} tiles: {output}")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("directory", type=Path, help="source XYZ cache for which you have offline rights")
    parser.add_argument("--bounds", nargs=4, type=float, metavar=("S", "W", "N", "E"))
    parser.add_argument("--zooms", nargs=2, type=int, default=(1, 20), metavar=("MIN", "MAX"))
    parser.add_argument("--zip", type=Path, help="build a new ZIP for replay or the Pi")
    parser.add_argument("--credit", help="short provider credit; defaults to the cache's attribution.txt")
    parser.add_argument("--select", action="store_true", help="open the native touch area selector")
    parser.add_argument("--template", help="authorized XYZ provider URL, with {z}, {x} and {y}")
    parser.add_argument("--format", choices=tuple(FORMATS), default="simple", help="format of the URL list")
    parser.add_argument("--urls", type=Path, help="write a new URL list without fetching tiles")
    parser.add_argument(
        "--download", action="store_true", help="download missing tiles from the chosen provider"
    )
    parser.add_argument("--interval", type=float, default=0.5, help="minimum interval between requests (s)")
    parser.add_argument("--strict", action="store_true", help="fail if the selected rectangle has holes")
    args = parser.parse_args()
    try:
        if args.select:
            from desktop.tile_planner import run

            run(args)
            return
        if args.urls:
            data = url_list(args.template, args.bounds, args.zooms, args.format)
            with args.urls.open("xb") as out:
                out.write(data)
            print(f"{coverage(args.bounds, args.zooms)[1]} URLs written to {args.urls}")
            if not args.download and not args.zip and not args.strict:
                return
        if args.download:

            def progress(n, count, totals):
                if n == count or n == 1 or n % 20 == 0:
                    print(f"{n}/{count} · {dict(totals)}", flush=True)

            download(
                args.directory,
                args.template,
                args.bounds,
                args.zooms,
                args.credit,
                interval=args.interval,
                progress=progress,
            )
        tiles, missing = audit(args.directory, args.zooms, args.bounds)
        if not tiles or (args.strict and missing):
            raise ValueError(f"{len(tiles)} available tiles; missing {missing} in requested rectangle")
        if args.zip:
            package(tiles, args.zip, args.credit or DirectoryTiles(args.directory).attribution)
    except (OSError, ValueError) as exc:
        parser.error(str(exc))


if __name__ == "__main__":
    main()
