"""Create a per-user x64 MSI from the sealed Windows portable bundle.

Run only the packaging step with 64-bit CPython 3.11 or 3.12 on Windows.
The installed app uses the bundled interpreter, not the packaging interpreter.
"""

import argparse
import sys
import tempfile
import tomllib
from pathlib import Path
from uuid import UUID, uuid5

ROOT = Path(__file__).resolve().parents[1]
UPGRADE = UUID("40c80279-8559-444a-88ea-183c8be46fa5")
PRODUCT = "RSX Flightdesk"
VERSION = tomllib.loads((ROOT / "pyproject.toml").read_text(encoding="utf-8"))["project"]["version"]


def guid(key):
    return "{" + str(uuid5(UPGRADE, key)).upper() + "}"


def payload(root):
    """Only include runtime files, never an operator's recordings or tile cache."""
    allowed = {"config.toml", "README.md", "Demo.cmd", "Replay.cmd", "Maps.cmd", "Flightdesk.exe"}
    directories = {"client", "docs", "_internal", "licenses"}
    files = []
    for path in sorted(root.rglob("*")):
        name = path.relative_to(root)
        if name.parts[0] not in directories and name.as_posix() not in allowed:
            raise ValueError(f"Use a fresh build directory. Unexpected path: {name}")
        if path.is_symlink() or not path.resolve().is_relative_to(root.resolve()):
            raise ValueError("The Windows release cannot contain links")
        if path.is_file():
            files.append(name)
    if not {"Flightdesk.exe", "config.toml", "client/flet.exe"} <= {p.as_posix() for p in files}:
        raise ValueError("Build the Windows portable directory first")
    return files


def add_ui(msi, db):
    msi.add_data(db, "TextStyle", [("Body", "Segoe UI", 9, None, 0), ("Title", "Segoe UI", 15, None, 1)])
    dlg = msi.Dialog(db, "Confirm", 50, 50, 345, 147, 3, PRODUCT, "Install", "Install", "Cancel")
    dlg.text("Heading", 15, 12, 315, 22, 3, r"{\Title}Install RSX Flightdesk?")
    dlg.text(
        "Body",
        15,
        44,
        315,
        56,
        3,
        "Installs Flightdesk for the current user in [INSTALLDIR] and adds Start menu shortcuts. "
        "This does not replace the 2026 station.",
    )
    dlg.pushbutton("Install", 195, 110, 62, 22, 3, "&Install", "Cancel").event("EndDialog", "Return")
    dlg.pushbutton("Cancel", 264, 110, 62, 22, 3, "Cancel", "Install").event("EndDialog", "Exit")
    done = msi.Dialog(db, "Complete", 50, 50, 340, 105, 3, PRODUCT, "Close", "Close", "Close")
    done.text("Heading", 15, 16, 310, 22, 3, r"{\Title}Setup complete")
    done.text("Body", 15, 45, 310, 16, 3, "Flightdesk is available from the Start menu.")
    done.pushbutton("Close", 255, 70, 65, 20, 3, "&Close", "Close").event("EndDialog", "Return")
    msi.add_data(
        db,
        "InstallUISequence",
        [
            ("FindRelatedProducts", None, 100),
            ("LaunchConditions", None, 150),
            ("CostInitialize", None, 800),
            ("FileCost", None, 900),
            ("CostFinalize", None, 1000),
            ("Confirm", "NOT Installed", 1200),
            ("ExecuteAction", None, 1300),
            ("Complete", "NOT Installed AND NOT REMOVE", -1),
        ],
    )


def create(msi, db, root, work, files):
    from msilib import sequence

    add = msi.add_data
    add(
        db,
        "Property",
        [
            ("DefaultUIFont", "Body"),
            ("ARPNOMODIFY", "1"),
            ("INSTALLLEVEL", "1"),
            ("UpgradeCode", "{" + str(UPGRADE).upper() + "}"),
            ("SecureCustomProperties", "OLDER;NEWER"),
        ],
    )
    upgrade = "{" + str(UPGRADE).upper() + "}"
    add(
        db,
        "Upgrade",
        [
            (upgrade, None, VERSION, None, 1, None, "OLDER"),
            (upgrade, VERSION, None, None, 2, None, "NEWER"),
        ],
    )
    add(db, "LaunchCondition", [("NOT NEWER", "A later version of Flightdesk is installed.")])
    for table in (
        "AdminExecuteSequence",
        "AdminUISequence",
        "InstallExecuteSequence",
        "AdvtExecuteSequence",
    ):
        rows = [entry for entry in getattr(sequence, table) if entry[2] > 0]
        if table == "InstallExecuteSequence":
            rows = [
                (
                    name,
                    condition,
                    140
                    if name == "FindRelatedProducts"
                    else 160
                    if name == "LaunchConditions"
                    else 1450
                    if name == "RemoveExistingProducts"
                    else n,
                )
                for name, condition, n in rows
            ]
        add(db, table, rows)
    add_ui(msi, db)
    add(
        db,
        "Directory",
        [
            ("TARGETDIR", None, "SourceDir"),
            ("LocalAppDataFolder", "TARGETDIR", "."),
            ("INSTALLDIR", "LocalAppDataFolder", "RSXFLI~1|RSX Flightdesk"),
            ("ProgramMenuFolder", "TARGETDIR", "."),
            ("Menu", "ProgramMenuFolder", "RSXFLI~1|RSX Flightdesk"),
        ],
    )
    add(
        db,
        "Feature",
        [("Flightdesk", None, PRODUCT, "Two-screen station and replay", 1, 1, "INSTALLDIR", 0)],
    )
    dirs = {Path("."): "INSTALLDIR"}
    parents = {p for file in files for p in file.parents if p != Path(".")}
    for i, path in enumerate(sorted(parents, key=lambda p: (len(p.parts), p.as_posix()))):
        logical = dirs[path] = f"D{i:05}"
        add(db, "Directory", [(logical, dirs[path.parent], f"{logical}|{path.name}")])

    # The component GUID is tied to its install location, not build order.
    # Use per-user registry key paths and remove only empty folders at uninstall.
    for path, code in dirs.items():
        component = "C" + code
        marker = "R" + code
        location = path.as_posix()
        add(db, "Component", [(component, guid(location), code, 256 | 4, None, marker)])
        add(
            db,
            "Registry",
            [(marker, 1, r"Software\RSX\Flightdesk\Components", guid(location), VERSION, component)],
        )
        add(db, "FeatureComponents", [("Flightdesk", component)])
        add(db, "RemoveFile", [("Clean" + code, component, None, code, 2)])
    add(db, "RemoveFile", [("CleanMenu", "CINSTALLDIR", None, "Menu", 2)])
    cabinet = []
    app = None
    for i, path in enumerate(files, 1):
        name = f"F{i:06}"
        if path.as_posix() == "Flightdesk.exe":
            app = name
        source = root / path
        short = name + (path.suffix[:4].upper() if path.suffix[1:].isalnum() else "")
        add(
            db,
            "File",
            [
                (
                    name,
                    "C" + dirs[path.parent],
                    short + "|" + path.name,
                    source.stat().st_size,
                    None,
                    None,
                    512,
                    i,
                )
            ],
        )
        cabinet.append((str(source), name))
    for i, (caption, args) in enumerate(
        (
            (PRODUCT, None),
            ("Flightdesk Demo", "--demo --windowed"),
            ("Flightdesk Replay", "--replay --windowed"),
            ("Flightdesk Maps", "--prepare-maps"),
        )
    ):
        add(
            db,
            "Shortcut",
            [
                (
                    f"Link{i}",
                    "Menu",
                    f"RSX{i}|{caption}",
                    "CINSTALLDIR",
                    f"[#{app}]",
                    args,
                    caption,
                    None,
                    None,
                    None,
                    1,
                    "INSTALLDIR",
                )
            ],
        )
    cab = work / "Flightdesk.cab"
    msi.FCICreate(str(cab), cabinet)
    add(db, "Media", [(1, len(files), None, "#Flightdesk.cab", None, None)])
    msi.add_stream(db, "Flightdesk.cab", str(cab))
    db.Commit()


def verify(msi, path, files):
    db = msi.OpenDatabase(str(path), msi.MSIDBOPEN_READONLY)
    for table, total in (
        ("File", len(files)),
        ("Shortcut", 4),
        ("Media", 1),
        ("Feature", 1),
        ("Dialog", 2),
    ):
        query = db.OpenView(f"SELECT * FROM {table}")
        query.Execute(None)
        n = 0
        while query.Fetch() is not None:
            n += 1
        query.Close()
        if n != total:
            raise ValueError(f"{table}: expected {total}, got {n}")
    print(f"Verified {len(files)} files, 4 shortcuts, 1 embedded cabinet, 2 dialogs")


def build(root, output):
    if sys.platform != "win32" or sys.version_info[:2] not in ((3, 11), (3, 12)):
        raise SystemExit("Run this packaging step with Windows CPython 3.11 or 3.12 x64")
    import msilib
    from msilib import schema

    if not msilib.AMD64:
        raise SystemExit("Use the x64 build of Python")
    files = payload(root)
    if output.exists():
        raise FileExistsError(output)
    output.parent.mkdir(exist_ok=True, parents=True)
    with tempfile.TemporaryDirectory(dir=output.parent) as tmp:
        work = Path(tmp)
        staged = work / "Flightdesk.msi"
        db = msilib.init_database(str(staged), schema, PRODUCT, guid("product:" + VERSION), VERSION, "RSX")
        try:
            create(msilib, db, root, work, files)
        finally:
            del db
        verify(msilib, staged, files)
        staged.rename(output)
    print(output)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("folder", type=Path, help="Flightdesk directory produced by build_windows.py")
    parser.add_argument("--output", type=Path, default=ROOT / "dist" / f"RSX-Flightdesk-{VERSION}-x64.msi")
    opts = parser.parse_args()
    build(opts.folder.resolve(), opts.output.resolve())
