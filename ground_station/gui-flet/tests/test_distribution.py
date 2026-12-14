import ast
import sys
import zipfile

import pytest
from rehearse import rehearse
from tiles import audit, extent, package

from desktop.launch import open_tiles
from desktop.settings import ROOT, Options
from flight.demo import CENTER
from flight.geo import TILE, project


def test_browser_boundary_only_allows_ui_model_flet_and_stdlib():
    allowed = sys.stdlib_module_names | {"flight", "ui", "flet", "__future__"}
    files = [ROOT / "src/replay.py"]
    for folder in ("flight", "ui"):
        files.extend((ROOT / "src" / folder).glob("*.py"))
    assert len(files) > 10
    for file in files:
        tree = ast.parse(file.read_text(encoding="utf-8"))
        imports = []
        for entry in ast.walk(tree):
            if isinstance(entry, ast.Import):
                imports.extend(alias.name for alias in entry.names)
            elif isinstance(entry, ast.ImportFrom) and not entry.level:
                imports.append(entry.module)
        assert {name.split(".")[0] for name in imports} <= allowed, file
        if file.parent.name == "flight":
            assert all(not name.startswith("flet") for name in imports)


def test_build_a_real_pack_and_reopen(tmp_path):
    root = tmp_path / "cache"
    z = 15
    col, row = [int(v // TILE) for v in project(CENTER, z)]
    tile = root / str(z) / str(col) / f"{row}.png"
    tile.parent.mkdir(parents=True)
    tile.write_bytes(b"test content")
    (root / "attribution.txt").write_text("Map provider", encoding="utf-8")
    (root / "secrets.txt").write_text("do not package")
    selected, missing = audit(root, (z, z), (*CENTER, *CENTER))
    assert not missing and selected == {(z, col, row): tile}
    pack = tmp_path / "demo.zip"
    package(selected, pack, "Map provider")
    with pytest.raises(FileExistsError):
        package(selected, pack, "Map provider")
    with zipfile.ZipFile(pack) as archive:
        assert sorted(archive.namelist()) == [f"{z}/{col}/{row}.png", "attribution.txt"]
    for source in (root, pack):
        provider, warning = open_tiles(Options(tiles=source))
        assert warning == "" and provider.attribution == "Map provider"
        assert provider.get(z, col, row) == b"test content"
        assert "1 of 2" in provider.check({z: (col, col + 2)})


def test_missing_and_malformed_caches_fall_back_to_grid(tmp_path):
    _, status = open_tiles(Options(tiles=tmp_path))
    assert "starting point" in status
    assert not open_tiles(Options(tiles=tmp_path, check_tiles=False))[1]
    broken = tmp_path / "bad.zip"
    broken.write_bytes(b"not a zip file")
    assert "coordinate grid" in open_tiles(Options(tiles=broken))[1]
    assert extent((-90, -180, 90, 180), 1) == (0, 0, 1, 1)
    with pytest.raises(ValueError):
        extent((90, 45, -90, 180), 11)
    with pytest.raises(ValueError):
        audit(tmp_path, (3, 1))
    with pytest.raises(ValueError):
        package({}, broken, "")


def test_virtual_clock_end_to_end(tmp_path):
    result = rehearse(tmp_path, 7200, 4)
    assert result.exists() and len(result.read_text(encoding="utf-8").splitlines()) == 7203


def test_every_project_module_parses_as_python_311():
    for folder in ("src", "tools", "tests"):
        for script in (ROOT / folder).rglob("*.py"):
            ast.parse(script.read_text(encoding="utf-8"), filename=str(script), feature_version=(3, 11))
