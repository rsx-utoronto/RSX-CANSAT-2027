"""Serve the published replay on this machine only. No station or upload endpoints."""

import argparse
import functools
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import ClassVar

WEB = Path(__file__).resolve().parents[1] / "dist" / "web"
if (Path(__file__).parent / "site" / "index.html").is_file():
    WEB = Path(__file__).parent / "site"


class StaticFiles(SimpleHTTPRequestHandler):
    extensions_map: ClassVar = {
        **SimpleHTTPRequestHandler.extensions_map,
        ".wasm": "application/wasm",
        ".mjs": "text/javascript",
        ".js": "text/javascript",
        ".svg": "image/svg+xml",
    }

    def log_message(self, *args):
        pass


def serve(path=WEB, port=0):
    if not (path / "index.html").is_file() or not (path / "app.tar.gz").is_file():
        raise SystemExit("Build with python tools/build_web.py first, or specify the extracted site.")
    return ThreadingHTTPServer(("127.0.0.1", port), functools.partial(StaticFiles, directory=str(path)))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--port", type=int, default=8080)
    parser.add_argument("--site", type=Path, default=WEB)
    opts = parser.parse_args()
    with serve(opts.site.resolve(), opts.port) as server:
        print(f"Replay: http://127.0.0.1:{server.server_port}/   (Ctrl+C to stop)", flush=True)
        try:
            server.serve_forever()
        except KeyboardInterrupt:
            pass
