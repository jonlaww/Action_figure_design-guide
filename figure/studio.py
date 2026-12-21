"""Local body studio: choose a body type, edit millimetres, see joints update.

  python3 figure/studio.py            then open http://127.0.0.1:8765

Standard library only. Listens on this machine alone and writes no files.
All sizing is done by body.solve, so the page and the command line agree.
"""

import argparse
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
from pathlib import Path
import webbrowser

import body

PAGE = Path(__file__).resolve().with_name("studio.html")
FIELDS = {"body_type", "torso_mm", "height_mm", "overrides", "printer"}


class Handler(BaseHTTPRequestHandler):
    def send(self, status, payload, kind="application/json"):
        data = payload if isinstance(payload, bytes) else json.dumps(payload).encode()
        self.send_response(status)
        self.send_header("Content-Type", kind + "; charset=utf-8")
        self.send_header("Content-Length", str(len(data)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(data)

    def do_GET(self):
        if self.path in ("/", "/index.html"):
            self.send(200, PAGE.read_bytes(), "text/html")
        elif self.path == "/types":
            self.send(200, dict(types=body.catalogue(), dimensions=list(body.BASE),
                                materials=sorted(body.lib.STRAIN_LIMIT), printer=body.PRINTER))
        else:
            self.send(404, dict(error="Not found"))

    def do_POST(self):
        if self.path != "/solve":
            return self.send(404, dict(error="Not found"))
        try:
            size = int(self.headers.get("Content-Length", 0))
            if not 0 < size <= 65536:
                raise ValueError("Request too large")
            req = json.loads(self.rfile.read(size))
            if not isinstance(req, dict) or set(req) - FIELDS:
                raise ValueError("Unexpected fields")
            self.send(200, body.solve(**req))
        except (ValueError, TypeError, KeyError) as e:
            self.send(400, dict(error=str(e)))

    def log_message(self, *args):
        pass


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--port", type=int, default=8765)
    p.add_argument("--open", action="store_true", help="Open the page in a browser")
    a = p.parse_args()
    server = ThreadingHTTPServer(("127.0.0.1", a.port), Handler)
    url = f"http://127.0.0.1:{a.port}"
    print("Body studio at", url, "- Ctrl-C to stop", flush=True)
    if a.open:
        webbrowser.open(url)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
