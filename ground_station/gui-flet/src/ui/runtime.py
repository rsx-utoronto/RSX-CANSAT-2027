"""A resized page is rebuilt; telemetry only updates the changing instruments."""

import asyncio
import logging

logger = logging.getLogger(__name__)


def mount(page, view):
    page.padding = 0
    page.spacing = 0
    active = True

    async def resize(e):
        view.refresh()

    async def stop(e):
        nonlocal active
        active = False

    async def refresh():
        while active:
            await asyncio.sleep(0.10)
            if not active:
                break
            try:
                if view.player:
                    view.player.tick()
                view.refresh()
                page.update()
            except Exception:
                if active:
                    logger.exception("Failed to refresh %s", page.title)
                return

    page.on_resize = resize
    page.on_disconnect = stop
    page.on_close = stop
    view.refresh(True)
    page.add(view.root)
    page.run_task(refresh)
