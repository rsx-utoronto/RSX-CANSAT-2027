"""Each native Flet window owns a page; they share one local source, not a web app."""

import asyncio
import contextlib
import importlib
import importlib.util
import logging
import os
import signal
import sys
import zipfile

import flet as ft

from flight.geo import TILE, ArchiveTiles, DirectoryTiles, project
from ui.common import Appearance
from ui.live import Dashboard
from ui.runtime import mount

from .operator import Operator
from .session import Worker

TITLES = {"live_data": "Live data", "command_panel": "Operator", "orientation": "Orientation"}
logger = logging.getLogger(__name__)


def native_environment():
    # Flet may otherwise transparently start a web server on headless machines.
    if sys.platform.startswith("linux") and not (os.getenv("DISPLAY") or os.getenv("WAYLAND_DISPLAY")):
        raise RuntimeError(
            "Run in a graphical desktop (X11, XWayland or Wayland). "
            "For browser replay use the separately published static app."
        )
    for name in (
        "FLET_DISPLAY_URL_PREFIX",
        "FLET_SERVER_PORT",
        "FLET_SERVER_UDS_PATH",
        "FLET_FORCE_WEB_SERVER",
        "FLET_DART_BRIDGE_PORT",
    ):
        if name in os.environ:
            raise RuntimeError(f"Unset {name} and launch with python src/main.py")


@contextlib.contextmanager
def native_backend():
    """Flet 1.1.4's Linux desktop check only recognizes X11.

    Keep the fix local to the lifetime of the native window group, including
    viewer restarts. Do not invent a DISPLAY or edit the installed package.
    """
    native_environment()
    if not (sys.platform.startswith("linux") and os.getenv("WAYLAND_DISPLAY") and not os.getenv("DISPLAY")):
        yield
        return
    runtime = importlib.import_module("flet.app")
    check = runtime.is_linux_server
    try:
        runtime.is_linux_server = lambda: False
        yield
    finally:
        runtime.is_linux_server = check


async def open_analysis(program):
    """Run a local chart generated from numeric data in a separate GUI process."""
    proc = await asyncio.create_subprocess_exec(sys.executable, "-I", "-", stdin=asyncio.subprocess.PIPE)
    await proc.communicate(program)
    if proc.returncode:
        raise RuntimeError("Matplotlib closed with an error; check the desktop plotting backend.")


def open_tiles(cfg):
    try:
        if cfg.tiles.suffix.lower() == ".zip" and not cfg.tiles.is_dir():
            if cfg.tiles.stat().st_size > 128 * 1024**2:
                raise ValueError("XYZ ZIP exceeds 128 MiB")
            source = ArchiveTiles(cfg.tiles.read_bytes())
        else:
            source = DirectoryTiles(cfg.tiles)
        warning = source.check(cfg.ranges) if cfg.check_tiles else ""
        if not warning and cfg.check_tiles and not cfg.ranges:
            x, y = project(cfg.center, cfg.zoom)
            if not source.get(cfg.zoom, int(x // TILE), int(y // TILE)):
                warning = f"Offline map: no tile at the starting point (z{cfg.zoom})"
        return source, warning
    except (OSError, ValueError, RuntimeError, zipfile.BadZipFile) as exc:
        return None, f"Offline map: {exc} · coordinate grid active"


async def launch(cfg, placement, *, player=None, simulate=False, joystick=True, on_ready=None):
    """Stop all windows on a primary close. The optional model can close on its own."""
    with native_backend():
        await _windows(cfg, placement, player, simulate, joystick, on_ready)


async def _windows(cfg, placement, player, simulate, joystick, on_ready):
    analysis = (
        open_analysis
        if not getattr(sys, "frozen", False) and importlib.util.find_spec("matplotlib")
        else None
    )
    if player and ("command_panel" in placement or simulate):
        raise ValueError("Replay cannot share a live session")
    if not set(placement).intersection(("command_panel", "live_data")):
        raise ValueError("Choose at least one primary window")
    look = Appearance(cfg.theme, cfg.colors, summary=cfg.summary_strip, pulse=cfg.phase_pulse)
    tiles, warning = open_tiles(cfg)
    if warning:
        logger.warning("%s", warning)
    source = player or Worker(cfg, simulate=simulate, joystick=joystick, warning=warning)
    loop = asyncio.get_running_loop()
    ready = {role: loop.create_future() for role in placement}
    windows = {}
    tasks = {}
    stopping = asyncio.Event()
    restarting = asyncio.Event()
    signals = {n: signal.getsignal(n) for n in (signal.SIGINT, signal.SIGTERM)}

    def interrupt(*_):
        loop.call_soon_threadsafe(stopping.set)

    async def restart_live():
        """Replace only the read-only client, without changing receiver ownership."""
        if restarting.is_set() or stopping.is_set() or "live_data" not in windows:
            return
        restarting.set()
        try:
            await asyncio.wait_for(windows["live_data"].page.window.destroy(), 3)
        except (TimeoutError, RuntimeError):
            if not stopping.is_set():
                logger.warning("The live window did not acknowledge the restart")

    async def open_view(role, pos):
        async def build(page):
            try:
                if page.web or page.pyodide:
                    raise RuntimeError("Native station requires a desktop client")
                title = "Flight replay" if role == "live_data" and player else TITLES[role]
                page.title = "RSX · " + title
                page.enable_screenshots = on_ready is not None
                window = page.window
                window.width, window.height = pos.width, pos.height
                window.left, window.top = pos.x, pos.y
                window.min_width, window.min_height = 360, 410
                window.frameless = pos.mode == "borderless"
                if role == "command_panel":
                    view = Operator(
                        page,
                        source,
                        look,
                        cfg,
                        restart_live=restart_live if "live_data" in placement else None,
                    )
                else:
                    view = Dashboard(
                        page,
                        source,
                        look,
                        tiles,
                        flight_only=role == "orientation",
                        replay=bool(player) and role == "live_data",
                        origin=cfg.center,
                        zoom=cfg.zoom,
                        horizon=cfg.horizon,
                        stale=cfg.stale,
                        analysis=analysis,
                    )

                async def keyboard(e):
                    if e.key == "F11" or e.key == "Escape" and window.full_screen:
                        window.full_screen = not window.full_screen

                page.on_keyboard_event = keyboard
                windows[role] = view
                mount(page, view)
                # Send bounds before fullscreen: the desktop selects the output at that position.
                window.visible = True
                page.update()
                if pos.mode == "fullscreen":
                    await asyncio.sleep(0.09)
                    window.full_screen = True
                    page.update()
                if not ready[role].done():
                    ready[role].set_result(view)
                elif role == "live_data":
                    for signum in signals:
                        signal.signal(signum, interrupt)
                    restarting.clear()
            except Exception as exc:
                if not ready[role].done():
                    ready[role].set_exception(exc)
                else:
                    logger.exception("Desktop page failed")
                with contextlib.suppress(Exception):
                    await page.window.destroy()

        try:
            while not stopping.is_set():
                await ft.run_async(build, view=ft.AppView.FLET_APP_HIDDEN, assets_dir=None)
                if role != "live_data" or not restarting.is_set() or stopping.is_set():
                    break
                # A single explicit restart, not an unbounded retry on a failed client.
                windows.pop(role, None)
                restarting.clear()
        finally:
            if not ready[role].done():
                ready[role].set_exception(RuntimeError(f"{role} closed before initialization"))
            if role != "orientation":
                stopping.set()

    async def close(role, view):
        if not tasks[role].done():
            with contextlib.suppress(Exception):
                await asyncio.wait_for(view.page.window.destroy(), 2)

    if not player:
        source.thread.start()
    try:
        for name, pos in placement.items():
            tasks[name] = asyncio.create_task(open_view(name, pos))
        await asyncio.wait_for(asyncio.gather(*ready.values()), timeout=120)
        # run_async installs its own signal handler for each app. Manage the group here.
        for signum in signals:
            signal.signal(signum, interrupt)
        if on_ready:
            await on_ready(windows)
        else:
            await stopping.wait()
    finally:
        stopping.set()
        if not player:
            source.stop.set()
        await asyncio.gather(*(close(name, view) for name, view in list(windows.items())))
        if tasks:
            _, pending = await asyncio.wait(tasks.values(), timeout=4)
            for task in pending:
                task.cancel()
            results = await asyncio.gather(*tasks.values(), return_exceptions=True)
            for result in results:
                if isinstance(result, Exception):
                    logger.error("Flet window: %s", result)
        if not player:
            source.close()
        for signum, handler in signals.items():
            signal.signal(signum, handler)
