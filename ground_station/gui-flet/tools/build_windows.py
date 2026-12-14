"""Bundle the native Python station and matching Flutter client on Windows."""

import argparse
import os
import shutil
import subprocess
import sys
import tempfile
from importlib import metadata
from pathlib import Path

from flet_desktop import ensure_client_cached

ROOT = Path(__file__).resolve().parents[1]


def build(output):
    if os.name != "nt":
        raise SystemExit("Build on Windows; the Raspberry Pi uses the Python launcher.")
    folder = output / "Flightdesk"
    if folder.exists():
        raise SystemExit(f"{folder} already exists; choose a new --output directory.")
    client = ensure_client_cached() / "flet"
    if not (client / "flet.exe").is_file():
        raise SystemExit("Missing Flet desktop client")
    output.mkdir(exist_ok=True, parents=True)
    with tempfile.TemporaryDirectory(dir=output) as work:
        args = [
            sys.executable,
            "-m",
            "PyInstaller",
            "--onedir",
            "--console",
            "--hide-console",
            "hide-early",
            "--name",
            "Flightdesk",
            "--noupx",
            "--distpath",
            str(output),
            "--workpath",
            work,
            "--specpath",
            work,
            "--log-level",
            "WARN",
            "--collect-all",
            "flet",
            "--collect-all",
            "flet_desktop",
            "--collect-submodules",
            "screeninfo",
            "--collect-submodules",
            "serial.tools",
            "--exclude-module",
            "flet_web",
            "--exclude-module",
            "flet_cli",
            "--exclude-module",
            "tkinter",
            str(ROOT / "src" / "main.py"),
        ]
        subprocess.run(args, cwd=ROOT, check=True)
    shutil.copytree(client, folder / "client")
    shutil.copytree(ROOT / "docs", folder / "docs")
    # Keep the licenses of the installed runtime libraries with the distribution.
    notices = folder / "licenses"
    notices.mkdir()
    python_license = Path(sys.base_prefix) / "LICENSE.txt"
    if python_license.exists():
        shutil.copyfile(python_license, notices / "Python.txt")
    for dist in metadata.distributions():
        for item in dist.files or ():
            if (
                item.is_absolute()
                or ".." in item.parts
                or not item.parts[0].endswith(".dist-info")
                or not item.name.upper().startswith(("LICENSE", "NOTICE", "COPYING"))
            ):
                continue
            target = notices / item
            target.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(dist.locate_file(item), target)
    for file in ["config.toml", "README.md"]:
        if (ROOT / file).is_file():
            shutil.copy2(ROOT / file, folder / file)
    for name, args in [
        ("Demo", "--demo --windowed"),
        ("Replay", "--replay --windowed"),
        ("Maps", "--prepare-maps"),
    ]:
        (folder / f"{name}.cmd").write_text(f'@echo off\n"%~dp0Flightdesk.exe" {args}\n', encoding="ascii")
    print(folder / "Flightdesk.exe")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, default=ROOT / "dist" / "win64")
    build(parser.parse_args().output.resolve())
