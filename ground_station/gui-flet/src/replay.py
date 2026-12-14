"""Dedicated browser entry point. Only portable packages are distributed."""

import flet as ft

from flight.demo import example_flight
from flight.model import Player
from ui.common import Appearance
from ui.live import Dashboard
from ui.runtime import mount


async def main(page):
    page.title = "RSX · Flight replay"
    player = Player(example_flight())
    player.seek(38)
    mount(page, Dashboard(page, player, Appearance(), replay=True))


if __name__ == "__main__":
    ft.run(main)
