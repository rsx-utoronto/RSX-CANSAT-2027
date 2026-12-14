"""Create a static, offline-capable Flet site from a portable source allowlist."""

import argparse
import shutil
import subprocess
import sys
import tarfile
import tempfile
from importlib import metadata
from pathlib import Path

from site_shell import customize

ROOT = Path(__file__).resolve().parents[1]


def package_sources(destination):
    src = ROOT / "src"
    shutil.copy2(src / "replay.py", destination / "main.py")
    for folder in ("flight", "ui"):
        dst = destination / folder
        dst.mkdir()
        for module in (src / folder).glob("*.py"):
            shutil.copy2(module, dst / module.name)
    # 'publish' installs requirements at runtime. Ship the Python modules locally
    # instead. msgpack includes a Python codec, so a host binary is never needed.
    pkgs = destination / "__pypackages__"
    for name in ("flet", "repath", "six", "msgpack"):
        dist = metadata.distribution(name)
        for record in dist.files:
            if ".." in record.parts or record.is_absolute():
                continue
            if record.suffix not in (".py", ".json") and not record.parts[0].endswith(".dist-info"):
                continue
            if record.name in ("RECORD", "direct_url.json", "INSTALLER", "REQUESTED"):
                continue
            target = pkgs / record
            target.parent.mkdir(exist_ok=True, parents=True)
            shutil.copyfile(dist.locate_file(record), target)


def build(output):
    cli = Path(sys.executable).with_name("flet.exe" if sys.platform == "win32" else "flet")
    if not cli.exists():
        raise SystemExit("Install flet-cli and flet-web in the active virtual environment.")
    if output.exists() and any(output.iterdir()) and not (output / ".rsx-replay").exists():
        raise SystemExit("Choose an empty directory or one previously built by this script.")
    with tempfile.TemporaryDirectory(prefix="flightdesk-") as temp:
        stage = Path(temp)
        site = stage / "site"
        app = stage / "app"
        app.mkdir()
        package_sources(app)
        subprocess.run(
            [
                str(cli),
                "publish",
                "main.py",
                "--no-cdn",
                "--app-name",
                "RSX Flight Replay",
                "--app-short-name",
                "RSX",
                "--route-url-strategy",
                "hash",
                "--app-description",
                "Read-only CanSat flight replay. Files stay on your device.",
                "--pwa-theme-color",
                "#142435",
                "--pwa-background-color",
                "#0A1420",
                "--distpath",
                str(site),
            ],
            cwd=app,
            check=True,
        )
        # The CLI injects flet==... into requirements even in --no-cdn mode.
        # Use just our allowlisted stage (including the installed, matching Flet)
        # as the payload, so the browser never needs to resolve a PyPI pin.
        with tarfile.open(site / "app.tar.gz", "w:gz") as tar:
            for item in app.iterdir():
                tar.add(item, arcname=item.name)
        with tarfile.open(site / "app.tar.gz") as tar:
            if "requirements.txt" in tar.getnames() or "pyproject.toml" in tar.getnames():
                raise RuntimeError("Unexpected online dependencies")
            if any(n.startswith("desktop/") or n.endswith((".pyd", ".so")) for n in tar.getnames()):
                raise RuntimeError("Native modules found in web package")
        customize(site)
        (site / ".rsx-replay").touch()
        shutil.copytree(site, output, dirs_exist_ok=True)
    print("Static replay site:", output)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, default=ROOT / "dist" / "web")
    build(parser.parse_args().output.resolve())
