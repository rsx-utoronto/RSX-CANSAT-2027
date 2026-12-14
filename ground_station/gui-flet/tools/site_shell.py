"""Small static launch shell for the Python-in-browser build."""

import json

MARK = """<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 100 100">
<rect width="100" height="100" rx="23" fill="#142435"/>
<g transform="rotate(28 50 50)">
<path fill="#69E4CB" d="M50 10 Q55 12 55 22 L56 37 86 55 86 62 56 53 55 73 66 82 66 87 50 82 34 87 34 82 45 73 44 53 14 62 14 55 44 37 45 22 Q45 12 50 10Z"/>
<path fill="#F1FAFF" d="M47 30 Q50 20 53 30 L53 35 47 35Z"/>
</g></svg>"""

LOADER = """
  <div id="loading" role="status" aria-label="Loading flight replay">
    <style>
      #loading { position:fixed; inset:0; display:grid; place-items:center;
         background:#0a1420; color:#eff6fb; font:500 16px/1.4 system-ui,sans-serif }
      #loading section { text-align:center; padding:24px }
      #loading img { width:76px; height:76px; display:block; margin:0 auto 18px }
      #loading strong { font-size:24px; font-weight:650; letter-spacing:-0.5px }
      #loading p { max-width:24em; color:#abc0d2; margin:8px auto }
      #loading progress { width:220px; margin-top:16px; height:6px; accent-color:#69e4cb }
    </style>
    <section>
      <img src="flight.svg" alt="">
      <strong>RSX · Flight replay</strong>
      <p>Starting the viewer in your browser.<br>Your recordings stay on this device.</p>
      <progress aria-label="Starting viewer"></progress>
    </section>
  </div>
"""


def customize(site):
    # The pinned CLI uses root URLs and a bare Pyodide ES module specifier.
    # Resolve from the current URL so a nested static site works too.
    index = site / "index.html"
    text = index.read_text(encoding="utf-8")
    replacements = {
        '<base href="/">': '<base href="./">',
        'flet.pyodideUrl="pyodide/': 'flet.pyodideUrl="./pyodide/',
        'flet.canvasKitBaseUrl="/canvaskit/";': 'flet.canvasKitBaseUrl=new URL("canvaskit/",document.baseURI).href;',
        'flet.entrypointBaseUrl="/";': "flet.entrypointBaseUrl=document.baseURI;",
        'flet.assetBase="/";': "flet.assetBase=document.baseURI;",
        'type="image/png" href="favicon.png"': 'type="image/svg+xml" href="flight.svg"',
        'href="icons/apple-touch-icon-192.png"': 'href="flight.svg"',
    }
    for before, after in replacements.items():
        text = text.replace(before, after)
    start, end = text.index('<div id="loading"'), text.index('<script src="flutter_bootstrap.js"')
    text = text[:start] + LOADER + text[end:]
    index.write_text(text, encoding="utf-8")
    (site / "flight.svg").write_text(MARK, encoding="utf-8")
    manifest = site / "manifest.json"
    spec = json.loads(manifest.read_text(encoding="utf-8"))
    spec["icons"] = [{"src": "flight.svg", "sizes": "any", "type": "image/svg+xml"}]
    manifest.write_text(json.dumps(spec, indent=2) + "\n", encoding="utf-8")
