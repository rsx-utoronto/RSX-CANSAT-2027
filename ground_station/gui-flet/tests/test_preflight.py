"""No real tile server, system installation or public map data required."""

import asyncio
import io
import threading
import zipfile
from pathlib import Path
from types import SimpleNamespace
from urllib.error import HTTPError

import flet as ft
import pytest
from build_msi import payload
from test_views import Page
from tiles import audit, package

from desktop.tile_planner import TilePlanner
from desktop.tile_source import coordinates, coverage, download, tile_url, url_list
from flight.demo import CENTER
from flight.geo import ArchiveTiles, DirectoryTiles

URL = "https://xyz.example.invalid/{z}/{x}/{y}.png"
BOUNDS = (*CENTER, *CENTER)
ZOOMS = (14, 15)
PNG = b"\x89PNG\r\n\x1a\nmock"


def test_preflight_region_urls_cache_download_and_pack(tmp_path):
    keys = list(coordinates(BOUNDS, ZOOMS))
    assert len(keys) == coverage(BOUNDS, ZOOMS)[1] == 2
    urls = url_list(URL, BOUNDS, ZOOMS).decode().splitlines()
    assert urls == [tile_url(URL, key) for key in keys]
    seen = []
    progress = []

    def fetch(request, timeout):
        assert timeout > 0
        seen.append(request.full_url)
        return io.BytesIO(PNG)

    totals = download(
        tmp_path,
        URL,
        BOUNDS,
        ZOOMS,
        "Provider",
        interval=0.1,
        fetch=fetch,
        progress=lambda n, count, stats: progress.append((n, count, stats)),
    )
    assert totals == {"saved": 2} and progress[-1][:2] == (2, 2)
    again = download(tmp_path, URL, BOUNDS, ZOOMS, "Provider", fetch=fetch)
    assert again == {"cached": 2} and seen == urls
    with pytest.raises(ValueError, match="attribution"):
        download(tmp_path, URL, BOUNDS, ZOOMS, "Another", fetch=fetch)
    provider = DirectoryTiles(tmp_path)
    assert provider.attribution == "Provider" and all(provider.get(*k) == PNG for k in keys)
    files, missing = audit(tmp_path, ZOOMS, BOUNDS)
    assert not missing
    path = tmp_path / "cache.zip"
    package(files, path, provider.attribution)
    archive = ArchiveTiles(path.read_bytes())
    assert archive.attribution == "Provider" and all(archive.get(*k) == PNG for k in keys)
    with zipfile.ZipFile(path) as z:
        assert z.testzip() is None


@pytest.mark.parametrize(
    "template",
    [
        "",
        URL.replace("{x}", "0"),
        "file:///{z}/{x}/{y}",
        "https://{x}.example.invalid/{z}/{y}",
        URL + "\nother",
        URL + "?{key}",
    ],
)
def test_invalid_url_rejected(template):
    with pytest.raises(ValueError):
        url_list(template, BOUNDS, ZOOMS)


@pytest.mark.parametrize(
    "style,marker",
    [
        ("with_paths", b"\t14/"),
        ("idm_batch", b"file=14_"),
        ("idm_cmd", b"IDMan.exe /d"),
        ("fdm_list", b"# Save as: 14/"),
        ("simple", b"https://"),
    ],
)
def test_list_formats_can_address_nested_cache_files(style, marker):
    payload = url_list(URL, BOUNDS, ZOOMS, style)
    assert marker in payload and payload.count(b"https://") == 2
    if style == "idm_cmd":
        with pytest.raises(ValueError):
            url_list(URL + '?value="', BOUNDS, ZOOMS, style)


def test_packaged_planner_works_without_a_station(tmp_path, monkeypatch):
    import main

    selected = []
    monkeypatch.setattr("desktop.tile_planner.run", selected.append)
    main.main(["--prepare-maps", "--tiles", str(tmp_path)])
    assert len(selected) == 1 and selected[0].directory == tmp_path
    with pytest.raises(SystemExit):
        main.arguments(["--prepare-maps", "--demo"])


def test_missing_tile_cancel_and_invalid_image(tmp_path):
    def missing(request, timeout):
        raise HTTPError(request.full_url, 404, "missing", None, None)

    assert download(tmp_path, URL, BOUNDS, (14, 14), "Demo", fetch=missing) == {"unavailable": 1}
    with pytest.raises(ValueError, match="PNG"):
        download(tmp_path, URL, BOUNDS, (14, 14), "Demo", fetch=lambda *a, **kw: io.BytesIO(b"<html>"))
    assert not list(tmp_path.rglob("*.png"))
    stop = threading.Event()
    stop.set()
    assert not download(tmp_path, URL, BOUNDS, ZOOMS, "Demo", stop=stop, fetch=missing)
    with pytest.raises(ValueError, match="limit"):
        url_list(URL, (-90, -180, 90, 180), ZOOMS)
    with pytest.raises(ValueError, match="bounds"):
        url_list(URL, None, ZOOMS)


def test_native_touch_planner_offline_selection(tmp_path):
    page = Page(1200, 770)
    page.add = lambda *a: None
    args = SimpleNamespace(
        directory=tmp_path, interval=0.5, bounds=None, zooms=(12, 16), template=URL, credit="Test"
    )
    planner = TilePlanner(page, args)
    assert planner.canvas.shapes and planner.images.controls == [] and planner.selecting
    before = planner.bounds
    asyncio.run(planner.begin(SimpleNamespace(local_position=ft.Offset(110, 200))))
    asyncio.run(planner.move(SimpleNamespace(local_position=ft.Offset(350, 400))))
    assert planner.bounds != before
    assert planner.bounds[0] < planner.bounds[2] and planner.bounds[1] < planner.bounds[3]
    planner.toggle_mode()
    center = planner.view.center
    asyncio.run(planner.move(SimpleNamespace(local_delta=ft.Offset(-50, 50))))
    assert planner.view.center != center
    planner.reset()
    assert planner.bounds == pytest.approx(before)
    page.width = 530
    asyncio.run(planner.resize(None))
    assert planner.map.width == 506
    asyncio.run(planner.confirm(None))
    assert page.pop_dialog().title.value == "Prepare offline imagery?"
    assert not list(tmp_path.iterdir())


def test_installer_only_accepts_a_clean_bundle(tmp_path):
    files = ["client/flet.exe", "Flightdesk.exe", "_internal/python.dll", "config.toml"]
    for name in files:
        f = tmp_path / name
        f.parent.mkdir(exist_ok=True)
        f.write_bytes(b"fixture")
    assert set(payload(tmp_path)) == {Path(name) for name in files}
    (tmp_path / "output").mkdir()
    with pytest.raises(ValueError, match="fresh build"):
        payload(tmp_path)
