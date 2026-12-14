"""Open, exercise and automatically close the three desktop views, on SIM only."""

import argparse
import asyncio
import shutil
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from desktop.launch import launch
from desktop.settings import Display, Options
from flight.telemetry import read_flight
from ui.chart_tools import axes_dialog, export_dialog


async def wait_for(condition, timeout=8):
    async with asyncio.timeout(timeout):
        while not condition():
            await asyncio.sleep(0.05)


async def exercise(views, output, full):
    async def press(dialog, labels):
        grid = dialog.content
        if hasattr(grid.controls[0], "controls"):
            grid = grid.controls[0]
        for label in labels:
            button = next(k for row in grid.controls[1:] for k in row.controls if k.content == label)
            await button.on_click(None)

    async def capture(name, view):
        view.page.update()
        if output:
            data = await view.page.take_screenshot(pixel_ratio=1, delay=340)
            assert data[:8] == b"\x89PNG\r\n\x1a\n"
            (output / f"{name}.png").write_bytes(data)

    live, console, model = (views[name] for name in ("live_data", "command_panel", "orientation"))
    assert live.source is model.source is console.source
    await wait_for(lambda: all(view.state.flight.count > 0 for view in views.values()))
    await asyncio.sleep(0.45)
    print("Native clients:", {name: (v.page.width, v.page.height) for name, v in views.items()}, flush=True)
    assert console.state.connection == "SIM"
    await capture("connection", console)
    console.submit("ping")
    await wait_for(lambda: any("Link OK" in x.text for x in console.state.responses))
    for index, name in enumerate(("mission", "setup", "calibration", "devices", "advanced"), start=1):
        console.switch(index)
        await capture(name, console)
    field = console.form.controls[-2].controls[0]
    keyboard = console.text_pad(field)
    await press(keyboard, "CMD,1011,TEST")
    await capture("keyboard", console)
    await keyboard.actions[-1].on_click(None)
    assert console.edit["custom"] == "CMD,1011,TEST"
    console.switch(2)
    await asyncio.sleep(0.3)
    profile = console.profiles()
    await capture("profiles", console)
    await profile.content.controls[1].controls[1].on_click(None)
    await wait_for(lambda: "156 samples" in console.state.profile_info)
    print("PASS: select long rehearsal on operator without transmitting pressure", flush=True)
    for key, chars, control in zip(
        ("lat", "lon", "radius"),
        ("38.376", "79.607±", "120"),
        console.form.controls[-2].controls,
        strict=True,
    ):
        dialog = console.keypad(
            key, {"lat": "Latitude", "lon": "Longitude", "radius": "Radius (m)"}[key], control
        )
        await press(dialog, chars)
        if key == "lon":
            await capture("number-pad", console)
        await dialog.actions[-1].on_click(None)
        console.page.update()
        await asyncio.sleep(0.3)
    console.request("gps", "lat", "lon", "radius")
    await wait_for(lambda: live.state.target == (38.376, -79.607, 120.0))
    await capture("live", live)
    await capture("model", model)
    live.expand("details")
    await capture("details", live)
    live.expand("details")
    live.expand(1)
    await capture("battery", live)
    chart = live.instruments[0]
    dialog = axes_dialog(chart)
    await dialog.content.controls[3].controls[2].on_click(None)
    await capture("battery-axes", live)
    await dialog.actions[-1].on_click(None)
    assert (1, 0) in live.nav.axes and (1, 1) not in live.nav.axes
    await capture("battery-fixed", live)
    png = await chart.image.capture(pixel_ratio=1)
    assert png[:4] == b"\x89PNG"
    if output:
        (output / "native-chart.png").write_bytes(png)
    download = export_dialog(chart)
    await capture("export", live)
    await download.actions[0].on_click(None)
    live.navigate("follow")
    live.expand(1)
    print("PASS: native dual axes, one fixed scale, plot PNG and export dialog", flush=True)
    console.switch(4)
    review = console.submit("servo", ("2", "20"))
    await capture("review", console)
    assert console.confirmation.action == "servo"
    # Run the same cancel handler as an actual confirmation dialog.
    await review.actions[0].on_click(None)
    assert console.confirmation is None
    await asyncio.sleep(0.3)
    console.submit("camera", ("1",))
    await wait_for(lambda: live.state.status.cameras[0] is True)
    assert not any("MEC,SERVO" in e.text for e in console.state.messages)
    console.panes[1].toggle()
    held = console.panes[1].shown
    console.submit("ping")
    await wait_for(lambda: console.state.responses[-1].text.startswith("Link OK"))
    console.switch(1)
    assert console.panes[1].shown == held
    console.panes[1].resume()
    assert console.panes[1].shown != held
    count = live.state.flight.count
    await console.restart_view(None)
    await wait_for(lambda: "live_data" in views and views["live_data"] is not live, timeout=25)
    live = views["live_data"]
    await wait_for(lambda: live.state.flight.count > count)
    assert live.source is console.source and live.state.writing and live.state.target
    print("PASS: viewer restart retains the active session, GPS target and packet history", flush=True)
    if full:
        await wait_for(lambda: live.state.flight.count >= 20, timeout=30)
        live.nav.inspect(live.data, 0.1)
        live.paint()
        pinned = live.nav.selection
        assert pinned.seconds == 5
        await wait_for(lambda: live.state.flight.count >= 23, timeout=10)
        assert live.nav.selection is pinned and live.state.writing
        await capture("inspect", live)
        live.navigate("follow")
        live.threshold = 0.25
        await wait_for(lambda: "STALE" in live.header.phase.value)
        await capture("stale", live)
        live.threshold = 3
        await wait_for(lambda: live.state.flight.count >= 39, timeout=30)
        assert live.state.status.phase == "APOGEE"
        await capture("flight", live)
        console.switch(4)
        await capture("operator", console)
        review = console.submit("log")
        await review.actions[1].on_click(None)
        await wait_for(lambda: any("transfer finished" in x.text for x in console.state.messages))
        await wait_for(lambda: live.state.flight.count >= 45, timeout=16)
        assert live.state.status.phase == "DESCENT"
        await capture("descent", model)
        await wait_for(lambda: live.state.flight.count >= 61, timeout=30)
        assert live.state.status.phase == "LANDED" and live.state.rejected == 0
        assert live.state.flight.latest.serial == 61
        assert live.state.flight.approach[-1].seconds == 52
        await capture("landing", live)
        print(
            "PASS: inspection during acquisition, stale warning, log exchange and real-time landing",
            flush=True,
        )
    review = console.submit("stop")
    await review.actions[1].on_click(None)
    await wait_for(lambda: live.state.stopped and not console.state.writing)
    print(
        "PASS: shared SIM, link, six sections, keypads, GPS, camera, log hold, cancel and stop", flush=True
    )
    await model.page.window.destroy()
    await asyncio.sleep(0.45)
    assert live.state.stopped and console.state.stopped
    print("PASS: orientation closes independently", flush=True)


async def test(output, full):
    if output:
        output.mkdir(exist_ok=True, parents=True)
    with tempfile.TemporaryDirectory() as temp:
        cfg = Options(output=Path(temp), check_tiles=False)
        placement = {
            "live_data": Display(16, 22, 1600, 900),
            "command_panel": Display(25, 28, 1920, 540),
            "orientation": Display(80, 55, 920, 720),
        }
        await launch(
            cfg, placement, simulate=True, joystick=False, on_ready=lambda v: exercise(v, output, full)
        )
        recordings = list(Path(temp).glob("*/telemetry_data.csv"))
        assert len(recordings) == 1
        packets = read_flight(recordings[0].read_text(encoding="utf-8"))
        assert packets
        if full:
            assert len(packets) == 61
            assert [p.seconds for p in packets] == list(range(61))
            downloaded = recordings[0].with_name("flight_logs.txt").read_text(encoding="utf-8")
            assert downloaded.startswith("$LOGFILE:BEGIN") and downloaded.strip().endswith("$LOGFILE:END")
            if output:
                shutil.copyfile(recordings[0], output / "simulated-flight.csv")
            print("PASS: 61 sent, 61 received, 61 reopened, no command or log rows on plots")
        print("PASS: CSV recording and clean shutdown")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--screenshots", type=Path)
    parser.add_argument(
        "--full-flight", action="store_true", help="run 61 real-time samples; keep CSV with screenshots"
    )
    args = parser.parse_args()
    asyncio.run(test(args.screenshots, args.full_flight))
