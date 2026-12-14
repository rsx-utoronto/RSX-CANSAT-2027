"""Test a static Pyodide build in an isolated Chromium context with no Internet."""

import argparse
import io
import sys
import threading
import zipfile
from pathlib import Path

from playwright.sync_api import expect, sync_playwright
from serve import WEB, serve

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
from flight.demo import frame
from flight.geo import Viewport
from flight.telemetry import read_flight


def tile_pack():
    # An original, tiny generated PNG. Avoid any external cartography in the test.
    import struct
    import zlib

    def block(tag, data):
        return struct.pack(">I", len(data)) + tag + data + struct.pack(">I", zlib.crc32(tag + data))

    image = (
        b"\x89PNG\r\n\x1a\n"
        + block(b"IHDR", struct.pack(">2I5B", 1, 1, 8, 2, 0, 0, 0))
        + block(b"IDAT", zlib.compress(b"\0\x20\x43\x3d"))
        + block(b"IEND", b"")
    )
    data = io.BytesIO()
    with zipfile.ZipFile(data, "w") as archive:
        for (z, x, y), *_ in Viewport((38.376, -79.608), 15).tiles(1700, 850):
            archive.writestr(f"tiles/{z}/{x}/{y}.png", image)
    return data.getvalue()


def exercise(browser, home, opts):
    page = browser.new_page(viewport={"width": 1600, "height": 900}, service_workers="block")
    page.set_default_timeout(8000)
    errors = []
    urls = set()

    def route(request):
        url = request.request.url
        if url.startswith((home, "blob:", "data:")) and request.request.method in ("GET", "HEAD"):
            urls.add(url)
            request.continue_()
        else:
            errors.append("Unexpected network request " + url)
            request.abort()

    def console(message):
        if message.type == "error" or "Traceback" in message.text or "Unhandled exception" in message.text:
            errors.append(message.text[:800])

    page.route("**/*", route)
    page.on("console", console)
    page.on("pageerror", lambda e: errors.append(str(e)))
    page.on("response", lambda r: None if r.ok else errors.append(f"HTTP {r.status} {r.url}"))
    page.on("websocket", lambda s: errors.append("Unexpected socket: " + s.url))
    body = page.locator("body")

    def photo(name):
        page.wait_for_timeout(350)
        if opts.screenshots:
            page.screenshot(path=opts.screenshots / f"{name}.png")

    def button(name):
        return page.get_by_role("button", name=name, exact=True).first

    def tap(name):
        el = button(name)
        # A new recording replaces the full Flutter semantics tree. Wait for
        # a laid-out control rather than a transient, detached predecessor.
        for _ in range(12):
            el.wait_for()
            rect = el.bounding_box()
            if rect and rect["width"] > 0 and rect["height"] > 0:
                break
            page.wait_for_timeout(75)
        else:
            raise AssertionError(f"Control not laid out: {name}")
        page.mouse.click(rect["x"] + rect["width"] / 2, rect["y"] + rect["height"] / 2)
        page.wait_for_timeout(260)

    def pick(label, name, data):
        with page.expect_file_chooser() as pending:
            tap(label)
        pending.value.set_files(
            {
                "name": name,
                "mimeType": "application/zip" if name.endswith(".zip") else "text/csv",
                "buffer": data,
            }
        )
        page.wait_for_timeout(420)

    try:
        page.goto(home)
        page.locator("flt-semantics-placeholder").first.wait_for(state="attached", timeout=45000)
        page.locator("flt-semantics-placeholder").first.evaluate("e => e.click()")
        expect(body).to_contain_text("APOGEE", timeout=60000)
        expect(body).to_contain_text("00:00:38")
        expect(body).not_to_contain_text("Start mission")
        photo("replay")
        tap("−5 s")
        expect(body).to_contain_text("00:00:33")
        tap("+5 s")
        expect(body).to_contain_text("00:00:38")
        tap("1×")
        button("2×").wait_for()
        tap("Play or pause")
        expect(body).not_to_contain_text("00:00:38")
        tap("Play or pause")
        tap("Restart replay")
        expect(body).to_contain_text("00:00:00")
        # Flutter exposes only the thumb (not its track) as the slider.
        start = page.get_by_role("slider").bounding_box()
        left = start["x"] + start["width"] / 2
        right = page.viewport_size["width"] - 169
        for end, phase in ((right, "LANDED"), ((left + right) / 2, "APOGEE")):
            slider = page.get_by_role("slider").bounding_box()
            y = slider["y"] + slider["height"] / 2
            page.mouse.move(slider["x"] + slider["width"] / 2, y)
            page.mouse.down()
            page.mouse.move(end, y, steps=12)
            page.mouse.up()
            page.wait_for_timeout(270)
            expect(body).to_contain_text(phase)
        tap("Demo")
        tap("Next packet")
        expect(body).to_contain_text("00:00:39")
        tap("Previous packet")
        expect(body).to_contain_text("00:00:38")
        tap("Altitude m")
        button("All plots").wait_for()
        page.mouse.click(565, 345)
        expect(body).to_contain_text("#")
        tap("Shorter time window")
        tap("Earlier")
        tap("Follow")
        photo("altitude")
        tap("Axes")
        photo("axes")
        tap("View all")
        for name, marker in (
            ("Visible CSV", b"MISSION_TIME"),
            ("SVG", b"<svg"),
            ("PNG", b"\x89PNG"),
            ("Matplotlib .py", b"# Flightdesk"),
        ):
            tap("Export")
            with page.expect_download(timeout=15000) as pending:
                tap(name)
            download = pending.value
            payload = download.path().read_bytes()
            assert payload.startswith(marker) and len(payload) > 150, (name, len(payload))
            if opts.screenshots:
                download.save_as(opts.screenshots / ("export-" + download.suggested_filename))
        print("PASS: chart axes and real CSV, SVG, PNG and Matplotlib downloads", flush=True)
        tap("All plots")
        tap("Open payload orientation")
        tap("Source: auto")
        button("Source: gyro").wait_for()
        page.mouse.move(835, 434)
        page.mouse.down()
        page.mouse.move(655, 398, steps=6)
        page.mouse.up()
        photo("orientation")
        tap("Reset view")
        tap("All plots")
        tap("More telemetry")
        expect(body).to_contain_text("Flight phases")
        tap("All plots")
        print("PASS: static chart, navigation, playback rate, attitude and detail controls", flush=True)
        data = opts.csv.read_bytes() if opts.csv else "\n".join(frame(t) for t in range(61)).encode()
        records = read_flight(data.decode("utf-8-sig"))
        pick("Open CSV", "field.csv", data)
        expect(body).to_contain_text("field.csv")
        expect(body).to_contain_text(records[0].fields["STATE"].replace("_", " "))
        tap("+5 s")
        expect(body).to_contain_text("00:00:05")
        photo("imported")
        pick("Open CSV", "invalid.csv", b"not,a,packet\n")
        expect(body).to_contain_text("Unable to open file")
        tap("OK")
        expect(body).to_contain_text("field.csv")
        noisy = [frame(n).split(",") for n in range(4)]
        for row in noisy:
            row[1] = "00:00:00"
        noisy[0][6] = "ERR"
        pick("Open CSV", "noisy.csv", ("\n".join(",".join(r) for r in noisy) + "\nbad row\n").encode())
        expect(body).to_contain_text("Recording opened with warnings")
        tap("OK")
        expect(body).to_contain_text("1 / 1 packets")
        tap("Next packet")
        expect(body).to_contain_text("2 / 2 packets")
        tap("Previous packet")
        expect(body).to_contain_text("1 / 1 packets")
        print("PASS: noisy CSV, partial fields and individual same-second packet steps", flush=True)
        tap("Demo")
        expect(body).to_contain_text("00:00:38")
        pick("Tiles ZIP", "map.zip", tile_pack())
        photo("tiles")
        tap("GPS track 8 satellites")
        tap("Zoom in")
        page.mouse.move(561, 375)
        page.mouse.down()
        page.mouse.move(437, 420, steps=8)
        page.mouse.up()
        tap("Follow GPS")
        tap("Zoom out")
        photo("gps")
        tap("All plots")
        print("PASS: local CSV, failed import recovery, demo, offline XYZ ZIP", flush=True)
        tap("Display")
        tap("Day")
        photo("light")
        page.set_viewport_size({"width": 1024, "height": 640})
        button("Details").wait_for()
        tap("Battery")
        photo("tablet")
        page.set_viewport_size({"width": 390, "height": 844})
        tap("Altitude")
        photo("phone")
        expect(body).to_contain_text("APOGEE")
        assert not errors, errors
        print(
            f"PASS: theme, tablet, phone, {len(urls)} unique local resources, no external requests or errors"
        )
    except Exception:
        photo("web-failure")
        print(ascii(body.aria_snapshot()[:2000]), errors[:6], flush=True)
        raise
    finally:
        page.close()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--channel", help="e.g. msedge or chrome; omit for Playwright's Chromium")
    parser.add_argument("--site", type=Path, default=WEB)
    parser.add_argument("--csv", type=Path, help="Optional 60 s mission recording starting at 0 s")
    parser.add_argument("--screenshots", type=Path)
    opts = parser.parse_args()
    if opts.screenshots:
        opts.screenshots.mkdir(exist_ok=True, parents=True)
    with serve(opts.site) as srv, sync_playwright() as pw:
        thread = threading.Thread(target=srv.serve_forever, daemon=True)
        thread.start()
        try:
            browser = pw.chromium.launch(
                channel=opts.channel, headless=True, args=["--enable-unsafe-swiftshader"]
            )
            try:
                exercise(browser, f"http://127.0.0.1:{srv.server_port}/", opts)
            finally:
                browser.close()
        finally:
            srv.shutdown()
            thread.join()


if __name__ == "__main__":
    main()
