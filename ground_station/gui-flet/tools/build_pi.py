"""Build a self-contained ARM64 dependency pack on a desktop. Never extracts native code."""

import argparse
import hashlib
import subprocess
import sys
import tarfile
import urllib.request
import zipfile
from email.parser import BytesParser
from pathlib import Path

from packaging.requirements import Requirement
from packaging.specifiers import SpecifierSet
from packaging.utils import canonicalize_name

ROOT = Path(__file__).resolve().parents[1]
CLIENT = "flet-linux-debian12-light-arm64.tar.gz"
CLIENT_SHA = "fea67eb0a3b91f02c1d532f6ac5948e169b8d385ca0a1d7c0f9776fc3179ff45"
RELEASE = f"https://github.com/flet-dev/flet/releases/download/v1.1.4/{CLIENT}"
PYTHONS = ("3.11", "3.12", "3.13", "3.14")
PLATFORMS = ("manylinux_2_28", "manylinux_2_27", "manylinux_2_24", "manylinux_2_17", "manylinux2014")
SOURCE_TOP = (
    ".gitignore",
    "requirements.txt",
    "pyproject.toml",
    "config.toml",
    "README.md",
    "setup_pi.sh",
    "run.sh",
)


def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def fetch(cache):
    binaries = cache / "wheels"
    binaries.mkdir(parents=True, exist_ok=True)
    for version in PYTHONS:
        cmd = [
            sys.executable,
            "-m",
            "pip",
            "download",
            "--only-binary=:all:",
            "--dest",
            str(binaries),
            "--python-version",
            version,
            "--implementation",
            "cp",
        ]
        for platform in PLATFORMS:
            cmd.extend(("--platform", platform + "_aarch64"))
        subprocess.run([*cmd, "-r", str(ROOT / "requirements.txt")], check=True)
    if not (cache / CLIENT).exists():
        with urllib.request.urlopen(RELEASE, timeout=90) as response:
            data = response.read()
        if hashlib.sha256(data).hexdigest() != CLIENT_SHA:
            raise RuntimeError("Unexpected Flet archive checksum")
        (cache / CLIENT).write_bytes(data)


def verify_client(path):
    if digest(path) != CLIENT_SHA:
        raise RuntimeError("Client checksum does not match the v1.1.4 release")
    with tarfile.open(path, mode="r:gz") as tar:
        for item in tar.getmembers():
            if (not item.name.startswith("flet/") and item.name != "flet") or ".." in item.name.split("/"):
                raise ValueError("Unexpected file in the Flet runtime")
            if not (item.isfile() or item.isdir()):
                raise ValueError("Expected a file or directory")
        entry = tar.getmember("flet/flet")
        head = tar.extractfile(entry).read(20)
        # 64-bit little endian ELF for AArch64 (EM_AARCH64).
        if head[:6] != b"\x7fELF\x02\x01" or head[18:20] != b"\xb7\x00" or not entry.mode & 0o111:
            raise RuntimeError("Unexpected desktop client architecture or permissions")
    print("Verified Flet v1.1.4 light: Linux ARM64 ELF and release SHA-256")


def verify_wheels(wheels, python):
    marker = {
        "python_version": python,
        "python_full_version": python + ".0",
        "extra": "",
        "sys_platform": "linux",
        "platform_machine": "aarch64",
        "platform_system": "Linux",
        "os_name": "posix",
    }
    index = {}
    for path in wheels:
        if not path.name.endswith("-any.whl"):
            if not path.name.endswith("_aarch64.whl"):
                raise ValueError(f"Non-ARM wheel: {path.name}")
            if f"-cp{python.replace('.', '')}-" not in path.name:
                continue
        with zipfile.ZipFile(path) as whl:
            package = next(n for n in whl.namelist() if n.endswith(".dist-info/METADATA"))
            meta = BytesParser().parsebytes(whl.read(package))
            name = canonicalize_name(meta["Name"])
            if name in index:
                raise ValueError(f"Multiple versions of {name} in cache; use a fresh cache")
            index[name] = meta
    requirements = (ROOT / "requirements.txt").read_text(encoding="utf-8").splitlines()
    for name, meta in index.items():
        if python + ".0" not in SpecifierSet(meta.get("Requires-Python", "")):
            raise RuntimeError(f"{name} requires a different Python")
        requirements.extend(meta.get_all("Requires-Dist", []))
    for expression in requirements:
        if not expression.strip() or expression.startswith("#"):
            continue
        req = Requirement(expression)
        if req.marker and not req.marker.evaluate(marker):
            continue
        required = index.get(canonicalize_name(req.name))
        if required is None or required["Version"] not in req.specifier:
            raise RuntimeError(f"Unresolved for Python {python}: {expression}")
    print(f"ARM64 CPython {python}: {len(index)} wheel metadata records, dependency closure OK")


def sources():
    for name in SOURCE_TOP:
        yield ROOT / name
    for folder in ("src", "tests", "tools"):
        yield from sorted((ROOT / folder).rglob("*.py"))
    yield from sorted((ROOT / "docs").glob("*.md"))


def add_file(bundle, path, name):
    entry = zipfile.ZipInfo.from_file(path, "gui-flet/" + name)
    entry.create_system = 3
    entry.external_attr = (0o100755 if name.endswith(".sh") else 0o100644) << 16
    data = path.read_bytes()
    if name.endswith(".sh"):
        data = data.replace(b"\r\n", b"\n")
    bundle.writestr(entry, data, compress_type=zipfile.ZIP_DEFLATED)


def build(cache, destination):
    client = cache / CLIENT
    verify_client(client)
    wheels = sorted((cache / "wheels").glob("*.whl"))
    for version in PYTHONS:
        verify_wheels(wheels, version)
    vendor = [client, *wheels]
    checksums = "".join(f"{digest(item)}  {item.relative_to(cache).as_posix()}\n" for item in vendor)
    destination.parent.mkdir(exist_ok=True, parents=True)
    with zipfile.ZipFile(destination, "w") as bundle:
        for item in sources():
            add_file(bundle, item, item.relative_to(ROOT).as_posix())
        for item in vendor:
            add_file(bundle, item, "vendor/arm64/" + item.relative_to(cache).as_posix())
        bundle.writestr("gui-flet/vendor/arm64/SHA256SUMS", checksums)
    with zipfile.ZipFile(destination) as bundle:
        if bundle.testzip() or not bundle.getinfo("gui-flet/run.sh").external_attr >> 16 & 0o111:
            raise RuntimeError("Bad distribution")
    print(destination)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--cache", type=Path, default=ROOT / "build" / "arm64")
    parser.add_argument("--fetch", action="store_true", help="download dependencies into the build cache")
    parser.add_argument("--output", type=Path, default=ROOT / "dist" / "Flightdesk-Pi-arm64.zip")
    args = parser.parse_args()
    if args.fetch:
        fetch(args.cache)
    build(args.cache, args.output)
