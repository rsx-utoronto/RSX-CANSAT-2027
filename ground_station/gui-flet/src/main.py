"""Run directly (python src/main.py), not via the single-window Flet dev server."""

import argparse
import asyncio
import logging
import os
import sys
from pathlib import Path

from desktop.launch import launch, native_environment
from desktop.settings import ROOT, THEMES, layout, monitors, read_options
from flight.demo import example_flight
from flight.model import Player
from flight.telemetry import ImportReport, read_flight


def arguments(argv=None):
    parser = argparse.ArgumentParser(description="RSX Flightdesk · two-screen ground station")
    screens = parser.add_mutually_exclusive_group()
    screens.add_argument("-g", "--graphs", action="store_true", help="show live data only")
    screens.add_argument("-c", "--commands", action="store_true", help="show operator panel only")
    sources = parser.add_mutually_exclusive_group()
    sources.add_argument(
        "-psim", "--demo", action="store_true", help="connect, calibrate and start the built-in simulator"
    )
    sources.add_argument(
        "--replay",
        nargs="?",
        const="",
        metavar="CSV",
        help="read-only flight review; omit CSV to open the example",
    )
    sources.add_argument(
        "--prepare-maps", action="store_true", help="open the standalone offline map selector"
    )
    sources.add_argument(
        "--smoke", action="store_true", help="run a short simulator/recording check, then close all views"
    )
    parser.add_argument("-vis", "--vis", action="store_true", help="add a separate orientation window")
    parser.add_argument(
        "--windowed",
        "--omit-screen-resolution",
        action="store_true",
        help="keep the windows movable instead of entering fullscreen",
    )
    parser.add_argument("--config", type=Path, default=ROOT / "config.toml")
    parser.add_argument("--theme", choices=THEMES)
    parser.add_argument("--tiles", type=Path, help="offline XYZ tile directory or ZIP")
    parser.add_argument("--output", type=Path, help="base directory for recordings")
    parser.add_argument("--profile", type=Path, help="SIMP input file")
    parser.add_argument("--no-joystick", action="store_true")
    parser.add_argument(
        "--list-displays", action="store_true", help="print monitor indices and bounds, then exit"
    )
    parser.add_argument("-debug", "--debug", action="store_true", help="enable diagnostic logging")
    args = parser.parse_args(argv)
    if args.replay is not None and args.commands:
        parser.error("There is no command panel in replay mode")
    return args


def configure(args):
    cfg = read_options(args.config)
    if args.theme:
        cfg.theme = args.theme
    for key in ("tiles", "output", "profile"):
        if getattr(args, key):
            setattr(cfg, key, getattr(args, key).resolve())
    roles = []
    if not args.commands:
        roles.append("live_data")
    if not args.graphs and args.replay is None:
        roles.append("command_panel")
    if args.vis:
        roles.append("orientation")
    player = None
    if args.replay is not None:
        if args.replay:
            path = Path(args.replay)
            report = ImportReport()
            packets = read_flight(path.read_text(encoding="utf-8-sig"), report=report)
            player = Player(packets, cfg.capacity, path.name, report)
        else:
            player = Player(example_flight(), cfg.capacity)
            player.seek(38)
    return cfg, roles, player


async def smoke(views):
    """Verify a deployed copy without opening a physical port."""
    async with asyncio.timeout(15):
        while not all(v.state.flight.count >= 3 for v in views.values()):
            await asyncio.sleep(0.1)
        for role, view in views.items():
            state = view.state
            if state.connection != "SIM" or not state.writing or state.recording_error:
                raise RuntimeError(state.recording_error or "Simulation not recording")
            print(f"{role}: {state.connection}, {state.flight.count} packets, recording")
    print("PASS: native deployment check")


def main(argv=None):
    args = arguments(argv)
    logging.basicConfig(level=logging.DEBUG if args.debug else logging.WARNING)
    try:
        if getattr(sys, "frozen", False):
            # Prefer the client shipped beside this executable over any global cache.
            for key in ("config", "tiles", "output", "profile"):
                if getattr(args, key):
                    setattr(args, key, getattr(args, key).resolve())
            if args.replay:
                args.replay = str(Path(args.replay).resolve())
            os.chdir(ROOT)
            client = ROOT / "client"
            if not (client / "flet.exe").is_file():
                raise RuntimeError("Extract the complete distribution, including the client folder")
            os.environ["FLET_VIEW_PATH"] = str(client)
        if args.list_displays:
            for index, display in enumerate(monitors()):
                print(f"{index}: {display.width}x{display.height} at ({display.x}, {display.y})")
            return
        native_environment()
        cfg, roles, player = configure(args)
        if args.prepare_maps:
            from desktop.tile_planner import MapOptions, run

            run(MapOptions(cfg.tiles, center=cfg.center))
            return
        placement = layout(roles, cfg.windows, monitors(), args.windowed)
        asyncio.run(
            launch(
                cfg,
                placement,
                player=player,
                simulate=args.demo or args.smoke,
                joystick=not (args.no_joystick or args.smoke),
                on_ready=smoke if args.smoke else None,
            )
        )
    except KeyboardInterrupt:
        pass
    except (OSError, ImportError, ValueError, TypeError, RuntimeError, TimeoutError) as exc:
        raise SystemExit(f"Flightdesk: {exc or 'desktop startup timed out'}") from exc


if __name__ == "__main__":
    main()
